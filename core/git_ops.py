"""Git add / commit / push 封装。"""
import subprocess
import sys
from dataclasses import dataclass


@dataclass
class GitChangedFile:
    """一个变更文件的状态信息。

    - index_status: 暂存区状态（如 'M', 'A', 'D', 'R'，空字符串表示未暂存）
    - worktree_status: 工作区状态（如 'M', 'D', '??'）
    - path: 展示用路径（重命名/复制时为 "old -> new"）
    - old_path / new_path: 重命名/复制时的原始路径与新路径，其余为空
    """
    index_status: str
    worktree_status: str
    path: str
    old_path: str = ""
    new_path: str = ""

    @property
    def submit_path(self) -> str:
        """暂存时传给 git add 的路径。重命名/复制取新路径，其余取 path。"""
        return self.new_path or self.path

    @property
    def status_label(self) -> str:
        """TortoiseGit 风格的中文状态描述。

        两列状态码都是**单字符**:
          index_status  : 暂存区 (空字符串表示未暂存)
          worktree_status: 工作区 (空字符串表示干净, '?' 表示未跟踪)

        未跟踪文件: idx='?'  wt='?'  (porcelain 显示为 "?? path")
        """
        idx = self.index_status or ""
        wt = self.worktree_status or ""

        # 未跟踪: 两列都是 '?'
        if idx == "?" or wt == "?":
            return "未跟踪"
        # 冲突
        if "U" in idx or "U" in wt:
            return "冲突"
        # 暂存后工作区又改了
        if idx and wt and idx == "M" and wt == "M":
            return "已暂存 + 修改"
        if idx and wt:
            # 暂存 + 工作区不同变更（如暂存 A 然后工作区 D）
            staged = self._simple_chinese(idx)
            working = self._simple_chinese(wt)
            return f"{staged} / {working}"
        # 只在暂存区
        if idx and not wt:
            return "已暂存" + self._simple_chinese(idx)
        # 只在工作区
        if wt and not idx:
            return self._simple_chinese(wt)
        return ""

    @staticmethod
    def _simple_chinese(code: str) -> str:
        """单字符状态码 → 简短中文。"""
        mapping = {
            "M": "修改",
            "A": "添加",
            "D": "删除",
            "R": "重命名",
            "C": "复制",
            "?": "未跟踪",
        }
        return mapping.get(code, code)

    @property
    def is_untracked(self) -> bool:
        return self.worktree_status == "?"


def _run_git(repo: str, *args: str) -> tuple:
    """在 repo 目录执行 git 命令，返回 (returncode, stdout, stderr)。

    Windows 下使用 creationflags + startupinfo 隐藏子进程的黑色控制台窗口。
    """
    cmd = ["git", *args]
    kwargs = {
        "cwd": repo,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        # CREATE_NO_WINDOW: 不创建新控制台 (0x08000000)
        # STARTF_USESHOWWINDOW + SW_HIDE: 不显示窗口
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0  # SW_HIDE
        kwargs["startupinfo"] = startupinfo
        kwargs["creationflags"] = 0x08000000
    proc = subprocess.run(cmd, **kwargs)
    return proc.returncode, proc.stdout, proc.stderr


def git_status(repo: str) -> list:
    """返回仓库中所有变更文件列表。

    解析 `git status --porcelain` 输出，每条记录为 GitChangedFile。
    仓库不存在或非 git 仓库时抛出 RuntimeError。
    """
    code, out, err = _run_git(repo, "status", "--porcelain", "-z")
    if code != 0:
        raise RuntimeError(f"git status failed: {err.strip()}")

    files = []
    # -z 模式下用 NUL 分隔；格式:
    #   普通条目:   XY <path>\0
    #   rename/copy: XY <old>\0<new>\0   (R/C 时紧跟新路径, 无状态码)
    tokens = [t for t in out.split("\x00") if t]
    i = 0
    while i < len(tokens):
        raw = tokens[i]
        if len(raw) < 3:
            i += 1
            continue
        index_status = raw[0] if raw[0] != " " else ""
        worktree_status = raw[1] if raw[1] != " " else ""
        path = raw[3:]
        old_path = ""
        new_path = ""
        # rename / copy: porcelain -z 的第一段是新路径，下一 token 是原路径
        if index_status in ("R", "C") and i + 1 < len(tokens):
            new_path = path
            old_path = tokens[i + 1]
            path = f"{old_path} -> {new_path}"
            i += 2
        else:
            i += 1
        files.append(GitChangedFile(
            index_status=index_status,
            worktree_status=worktree_status,
            path=path,
            old_path=old_path,
            new_path=new_path,
        ))
    return files


def git_commit_push(repo: str, message: str, files: list = None,
                   progress_callback=None) -> None:
    """执行 git add -> commit -> push。失败时抛出 RuntimeError。

    Args:
        repo: Git 仓库路径。
        message: 提交信息。
        files: 要暂存的文件相对路径列表。None 或空列表时等同于 `git add -A`；
               传列表时只 add 指定文件（选择性提交）。
        progress_callback: 可选回调 func(stage: str)，每个 git 步骤前调用。
    """
    def _cb(stage: str):
        if progress_callback is not None:
            try:
                progress_callback(stage)
            except Exception:
                pass

    if not repo:
        raise RuntimeError("Git repository path is empty")

    # 1. add
    _cb("stage_add")
    if files:
        # 去重并剔除空路径；重命名文件必须传新路径（旧路径已不存在）
        add_paths = list(dict.fromkeys(p for p in files if p))
        code, _, err = _run_git(repo, "add", "--", *add_paths)
    else:
        code, _, err = _run_git(repo, "add", "-A")
    if code != 0:
        raise RuntimeError(f"git add failed: {err.strip()}")

    # 2. commit
    _cb("stage_commit")
    code, _, err = _run_git(repo, "commit", "-m", message)
    if code != 0:
        # 无变更时 git commit 返回非零，不算错误
        if "nothing to commit" not in err and "no changes" not in err.lower():
            raise RuntimeError(f"git commit failed: {err.strip()}")
        # 无变更，提前返回，不执行 push
        return

    # 3. push
    _cb("stage_push")
    code, _, err = _run_git(repo, "push")
    if code != 0:
        raise RuntimeError(f"git push failed: {err.strip()}")
