"""通过 OpenAI 兼容的 chat/completions 接口生成周报正文。"""
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from urllib.parse import urlparse

from config.i18n import I18n
from config.settings import AppSettings
from core.note_ops import _friday_of_week


def _resource_path(*parts) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def _load_prompt() -> str:
    path = _resource_path("docs", "周报提示词")
    try:
        with open(path, "r", encoding="utf-8") as f:
            prompt = f.read()
    except OSError:
        raise ValueError(I18n.tr("ai.error.prompt_missing"))
    # 文档末尾是供手工粘贴的占位区，API 的原始记录由 user 消息单独传入。
    return prompt.split("待整理的工作记录", 1)[0].strip()


def _chat_completions_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(I18n.tr("ai.error.invalid_url"))
    return url


def _response_text(response) -> str:
    try:
        raw = response.read()
        data = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError(I18n.tr("ai.error.response_json"))

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ValueError(I18n.tr("ai.error.response_structure"))
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    if not isinstance(content, str):
        raise ValueError(I18n.tr("ai.error.response_structure"))
    return content


def _clean_output(text: str) -> str:
    """去掉代码围栏、重复的日期标题和“本周工作内容”章节行。"""
    text = text.strip()
    fence = re.match(r"^```(?:markdown|md)?\s*\n(.*?)\n```$", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()

    lines = text.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines:
        title = lines[0].strip()
        if re.match(
            r"^(?:#{1,6}\s*)?(?:\*\*)?\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}"
            r"\s*周报(?:\*\*)?$",
            title,
        ):
            lines.pop(0)

    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.fullmatch(
        r"(?:#{1,6}\s*)?(?:\*\*)?本周工作内容(?:\*\*)?[：:]?",
        lines[0].strip(),
    ):
        lines.pop(0)
    return "\n".join(lines).strip()


def _http_error_message(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace").strip()
    except OSError:
        body = ""
    message = ""
    if body:
        try:
            data = json.loads(body)
            error = data.get("error", {})
            message = error.get("message", "") if isinstance(error, dict) else str(error)
        except json.JSONDecodeError:
            message = body
    return (message or str(exc))[:800]


def _http_error_key(code: int) -> str:
    if code in (401, 403):
        return "ai.error.http_auth"
    if code == 402:
        return "ai.error.http_quota"
    if code in (400, 422):
        return "ai.error.http_bad_request"
    if code == 404:
        return "ai.error.http_not_found"
    if code == 429:
        return "ai.error.http_rate_limited"
    if code >= 500:
        return "ai.error.http_server"
    return "ai.error.http"


def _redact(text: str, api_key: str) -> str:
    return text.replace(api_key, "***") if api_key else text


def generate_weekly_report(records: str, target_date: date) -> str:
    """将日报原文发送到所配置的兼容服务，返回可编辑的周报正文。"""
    if not records.strip():
        raise ValueError(I18n.tr("weekly.no_daily"))

    settings = AppSettings()
    base_url = settings.get("ai.base_url", "").strip()
    api_key = settings.get("ai.api_key", "").strip()
    model = settings.get("ai.model", "").strip()
    provider = settings.get("ai.provider", "deepseek")
    timeout_value = settings.get("ai.timeout", 120)
    if not base_url:
        raise ValueError(I18n.tr("ai.error.missing_base_url"))
    if not model:
        raise ValueError(I18n.tr("ai.error.missing_model"))
    if not api_key and provider != "ollama":
        raise ValueError(I18n.tr("ai.error.missing_api_key"))
    try:
        timeout = float(timeout_value)
    except (TypeError, ValueError):
        timeout = 0
    if timeout <= 0:
        raise ValueError(I18n.tr("ai.error.invalid_timeout", timeout=timeout_value))

    friday = _friday_of_week(target_date)
    user_prompt = (
        f"本次周报日期：{friday.strftime('%Y.%m.%d')}\n\n"
        f"待整理的本周每日工作记录如下：\n\n{records.strip()}"
    )
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": _load_prompt()},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
    }, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        _chat_completions_url(base_url), data=payload, headers=headers, method="POST"
    )

    url = request.full_url
    timeout_text = f"{timeout:g}"
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = _response_text(response)
    except urllib.error.HTTPError as exc:
        message = _redact(_http_error_message(exc), api_key)
        error_key = _http_error_key(exc.code)
        raise ValueError(I18n.tr(
            error_key, code=exc.code, message=message, url=url
        ))
    except TimeoutError:
        raise ValueError(I18n.tr("ai.error.timeout", timeout=timeout_text, url=url))
    except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError):
            raise ValueError(I18n.tr("ai.error.timeout", timeout=timeout_text, url=url))
        message = _redact(str(reason), api_key)
        raise ValueError(I18n.tr("ai.error.network", error=message, url=url))

    result = _clean_output(content)
    if not result:
        raise ValueError(I18n.tr("ai.error.empty"))
    return result
