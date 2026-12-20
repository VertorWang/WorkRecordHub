"""安装器在线更新：检查版本、下载安装器并进行完整性校验。

远程 version.json 至少包含：
  { "version": "1.2.0", "download_url": "...", "changelog": "..." }
自动安装还要求提供 64 位十六进制 sha256；size 为可选的字节数。

更新地址从设置 update.remote_url 读取；未配置时不做任何网络请求。
"""
import hashlib
import json
import os
import re
import tempfile
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from config.settings import AppSettings
from version import get_version


_TIMEOUT = 10  # seconds
_CHUNK_SIZE = 64 * 1024
_MAX_INSTALLER_SIZE = 300 * 1024 * 1024
_MAX_METADATA_SIZE = 1024 * 1024


@dataclass(frozen=True)
class UpdateInfo:
    has_update: bool
    version: str
    changelog: str
    download_url: str
    sha256: str = ""
    size: int = 0


class DownloadCancelled(RuntimeError):
    """用户主动取消下载。"""


def get_remote_url() -> str:
    """更新信息地址（设置 update.remote_url）。未配置时返回空串。"""
    return (AppSettings().get("update.remote_url", "") or "").strip()


def _validate_url(url: str):
    """正式更新必须使用 HTTPS；本机回环 HTTP 仅用于自动化测试。"""
    parsed = urlparse(url)
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return
    raise ValueError("update URL must use HTTPS")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """在跟随跳转前验证目标，避免 HTTPS 被降级为公网 HTTP。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _urlopen(req):
    return urllib.request.build_opener(_SafeRedirectHandler).open(req, timeout=_TIMEOUT)


def _fetch_remote(url: str) -> dict:
    """读取远程 version.json，并限制元数据大小。"""
    _validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "WorkRecordHub-Updater"})
    with _urlopen(req) as resp:
        _validate_url(resp.geturl())
        data = resp.read(_MAX_METADATA_SIZE + 1)
    if len(data) > _MAX_METADATA_SIZE:
        raise ValueError("update metadata is too large")
    result = json.loads(data.decode("utf-8"))
    if not isinstance(result, dict):
        raise ValueError("update metadata must be a JSON object")
    return result


def check_update(remote_url: str = None) -> UpdateInfo:
    """检查更新；地址未配置、元数据无效或请求失败时抛出异常。"""
    from packaging.version import Version, InvalidVersion

    url = (remote_url or get_remote_url()).strip()
    if not url:
        raise RuntimeError("update URL is not configured")

    remote = _fetch_remote(url)
    remote_ver_raw = str(remote.get("version", "0"))
    try:
        local_ver = Version(get_version())
        remote_ver = Version(remote_ver_raw)
    except InvalidVersion as exc:
        raise ValueError("invalid version in update metadata") from exc

    try:
        size = max(0, int(remote.get("size", 0) or 0))
    except (TypeError, ValueError):
        size = 0
    return UpdateInfo(
        has_update=remote_ver > local_ver,
        version=remote_ver_raw,
        changelog=str(remote.get("changelog", "") or ""),
        download_url=str(remote.get("download_url", "") or "").strip(),
        sha256=str(remote.get("sha256", "") or "").strip().lower(),
        size=size,
    )


def update_download_dir() -> str:
    """安装器下载目录，不放在程序目录中，避免覆盖安装时丢失。"""
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(root, "WorkRecordHub", "updates")


def _file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def download_installer(info: UpdateInfo, directory: str = None,
                       progress_callback=None, cancel_event=None) -> str:
    """下载并校验安装器，成功后返回正式文件路径。

    文件先写入 .part；取消、大小不符或 SHA256 不符时均不会替换正式文件。
    """
    if not info.download_url:
        raise ValueError("update download URL is empty")
    if not re.fullmatch(r"[0-9a-f]{64}", info.sha256 or ""):
        raise ValueError("a valid SHA256 is required for automatic update")
    if info.size > _MAX_INSTALLER_SIZE:
        raise ValueError("update installer exceeds the size limit")
    _validate_url(info.download_url)

    directory = directory or update_download_dir()
    os.makedirs(directory, exist_ok=True)
    safe_version = re.sub(r"[^0-9A-Za-z._-]", "_", info.version) or "latest"
    final_path = os.path.join(directory, f"WorkRecordHubSetup-{safe_version}.exe")
    part_path = final_path + ".part"

    # 已下载且校验通过的安装器可以直接复用。
    if os.path.isfile(final_path):
        if (not info.size or os.path.getsize(final_path) == info.size) \
                and _file_sha256(final_path) == info.sha256:
            if progress_callback:
                progress_callback(info.size, info.size)
            return final_path

    req = urllib.request.Request(
        info.download_url, headers={"User-Agent": "WorkRecordHub-Updater"}
    )
    received = 0
    try:
        with _urlopen(req) as resp:
            _validate_url(resp.geturl())
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except ValueError:
                total = 0
            if total > _MAX_INSTALLER_SIZE:
                raise ValueError("update installer exceeds the size limit")
            if info.size and total and total != info.size:
                raise ValueError("update installer Content-Length mismatch")
            if progress_callback:
                progress_callback(0, info.size or total)

            with open(part_path, "wb") as f:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise DownloadCancelled()
                    chunk = resp.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > _MAX_INSTALLER_SIZE:
                        raise ValueError("update installer exceeds the size limit")
                    if info.size and received > info.size:
                        raise ValueError("update installer exceeds the declared size")
                    f.write(chunk)
                    if progress_callback:
                        progress_callback(received, info.size or total)

        if info.size and received != info.size:
            raise ValueError("update installer size mismatch")
        if _file_sha256(part_path) != info.sha256:
            raise ValueError("update installer SHA256 mismatch")
        os.replace(part_path, final_path)
        return final_path
    except Exception:
        try:
            os.remove(part_path)
        except FileNotFoundError:
            pass
        raise
