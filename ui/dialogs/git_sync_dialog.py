"""仓库同步对话框：列出变更文件 → 勾选 → 填写提交信息 → 提交 + 推送。

Git 操作全部在后台 QThread 中执行，避免阻塞 UI；
Windows 下通过 creationflags 隐藏子进程的黑色控制台窗口（见 core/git_ops.py）。
"""
from datetime import date

from PySide6.QtCore import Qt, QThread, Signal, QObject, Slot
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QTextEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QPushButton,
    QLabel, QMessageBox, QAbstractItemView, QProgressBar,
)
from PySide6.QtGui import QColor, QBrush

from config.i18n import I18n
from config.settings import AppSettings
from core.git_ops import git_status, git_commit_push, GitChangedFile


# 状态码 -> 颜色
_STATUS_COLORS = {
    "M": "#D29922",   # modified  橙
    "A": "#569A37",   # added     绿
    "D": "#E04545",   # deleted   红
    "R": "#CB7820",   # renamed   橙棕
    "C": "#797EAD",   # copied    紫
    "?": "#8C8C8C",   # untracked 灰（显示 ?? 时只取一个 ?）
    "U": "#BC2F2F",   # unmerged  深红
}


def _status_color(f: GitChangedFile) -> str:
    """从原始状态码 (index + worktree) 中挑一个颜色。"""
    # 未跟踪优先
    if f.worktree_status == "?" or f.index_status == "?":
        return _STATUS_COLORS["?"]
    for ch in (f.index_status or "") + (f.worktree_status or ""):
        if ch in _STATUS_COLORS:
            return _STATUS_COLORS[ch]
    return "#333333"


class _GitWorker(QObject):
    """后台线程执行 Git 操作的 Worker。"""

    # 进度信号：传一个 stage 标识（"status" / "stage_add" / "stage_commit" / "stage_push"）
    progress = Signal(str)

    # git_status 结果信号
    status_done = Signal(list)
    status_error = Signal(str)

    # git_commit_push 结果信号
    commit_push_done = Signal()
    commit_push_error = Signal(str)

    def run_status(self, repo: str):
        try:
            self.progress.emit("stage_status")
            files = git_status(repo)
            self.status_done.emit(files)
        except Exception as e:
            self.status_error.emit(str(e))

    def run_commit_push(self, repo: str, message: str, files: list):
        try:
            # 用闭包把 progress 信号桥接给 git_ops 的 progress_callback
            def _on_stage(stage: str):
                self.progress.emit(stage)

            git_commit_push(repo, message, files=files, progress_callback=_on_stage)
            self.commit_push_done.emit()
        except Exception as e:
            self.commit_push_error.emit(str(e))


class RepoSyncDialog(QDialog):
    """Git 仓库同步对话框。"""

    # 主线程 -> 后台线程的任务请求信号（Qt 自动跨线程排队投递，
    # 比 QMetaObject.invokeMethod 按名字调用更可靠）
    _request_status = Signal(str)
    _request_commit_push = Signal(str, str, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._s = AppSettings()
        self._repo = self._s.get("paths.git_repo", "")
        self._files: list[GitChangedFile] = []
        self._check_items: list[QTableWidgetItem] = []  # 第一列的 checkbox item

        # 后台线程
        self._thread = None
        self._worker = None

        self._build_ui()
        self._refresh()

    # ------------------------------------------------------------------
    # 后台线程管理
    # ------------------------------------------------------------------
    def _start_worker(self):
        """创建 worker + thread 并连接信号。"""
        self._thread = QThread(self)
        self._worker = _GitWorker()
        self._worker.moveToThread(self._thread)
        # 主线程 -> worker 的请求（跨线程自动排队）
        self._request_status.connect(self._worker.run_status)
        self._request_commit_push.connect(self._worker.run_commit_push)
        # worker -> 主线程的结果
        self._worker.progress.connect(self._on_progress)
        self._worker.status_done.connect(self._on_status_done)
        self._worker.status_error.connect(self._on_status_error)
        self._worker.commit_push_done.connect(self._on_commit_push_done)
        self._worker.commit_push_error.connect(self._on_commit_push_error)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.start()

    def _stop_worker(self):
        """停止并清理后台线程。"""
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(5000)
            self._thread = None
            self._worker = None

    def closeEvent(self, event):
        """关闭窗口时确保后台线程已清理。"""
        self._stop_worker()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.setWindowTitle(I18n.tr("git.sync.title"))
        self.resize(720, 520)

        root = QVBoxLayout(self)

        # 仓库路径行
        repo_row = QHBoxLayout()
        repo_row.addWidget(QLabel(I18n.tr("git.sync.repo_label")))
        self._repo_edit = QLineEdit(self._repo)
        self._repo_edit.setReadOnly(False)
        repo_row.addWidget(self._repo_edit, 1)
        self._refresh_btn = QPushButton(I18n.tr("git.sync.refresh"))
        self._refresh_btn.clicked.connect(self._refresh)
        repo_row.addWidget(self._refresh_btn)
        root.addLayout(repo_row)

        # 文件表格
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels([
            I18n.tr("git.sync.col_select"),
            I18n.tr("git.sync.col_status"),
            I18n.tr("git.sync.col_path"),
        ])
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.NoSelection)
        self._table.setAlternatingRowColors(True)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        root.addWidget(self._table, 1)

        # 全选 / 全不选 按钮
        select_row = QHBoxLayout()
        self._select_all_btn = QPushButton(I18n.tr("git.sync.select_all"))
        self._select_all_btn.clicked.connect(lambda: self._set_all_checks(Qt.Checked))
        self._select_none_btn = QPushButton(I18n.tr("git.sync.select_none"))
        self._select_none_btn.clicked.connect(lambda: self._set_all_checks(Qt.Unchecked))
        self._count_label = QLabel("")
        select_row.addWidget(self._select_all_btn)
        select_row.addWidget(self._select_none_btn)
        select_row.addStretch(1)
        select_row.addWidget(self._count_label)
        root.addLayout(select_row)

        # 提交信息
        root.addWidget(QLabel(I18n.tr("git.sync.commit_msg")))
        self._msg_edit = QTextEdit()
        self._msg_edit.setFixedHeight(70)
        template = self._s.get("git.commit_template", "") or "Update {date}"
        # 填充默认模板占位符
        try:
            default_msg = template.format(date=date.today().isoformat())
        except Exception:
            default_msg = template
        self._msg_edit.setPlainText(default_msg)
        root.addWidget(self._msg_edit)

        # 进度区（操作期间显示）
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 0)       # busy 模式：无限循环动画
        self._progress_bar.setFixedHeight(16)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setVisible(False)

        self._progress_label = QLabel()
        self._progress_label.setAlignment(Qt.AlignCenter)
        self._progress_label.setVisible(False)

        root.addWidget(self._progress_bar)
        root.addWidget(self._progress_label)

        # 底部按钮
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self._cancel_btn = QPushButton(I18n.tr("config.button.cancel"))
        self._cancel_btn.clicked.connect(self.reject)
        self._commit_push_btn = QPushButton(I18n.tr("git.sync.commit_push"))
        self._commit_push_btn.setDefault(True)
        self._commit_push_btn.clicked.connect(self._on_commit_push)
        bottom.addWidget(self._cancel_btn)
        bottom.addWidget(self._commit_push_btn)
        root.addLayout(bottom)

    # ------------------------------------------------------------------
    # 数据刷新（异步）
    # ------------------------------------------------------------------
    def _set_busy(self, busy: bool):
        """设置所有控件的忙碌状态（禁用交互 + 显示进度条）。"""
        self._refresh_btn.setEnabled(not busy)
        self._commit_push_btn.setEnabled(not busy)
        self._repo_edit.setEnabled(not busy)
        self._select_all_btn.setEnabled(not busy)
        self._select_none_btn.setEnabled(not busy)
        self._msg_edit.setEnabled(not busy)
        self._table.setEnabled(not busy)
        self._progress_bar.setVisible(busy)
        self._progress_label.setVisible(busy)
        if busy:
            self._commit_push_btn.setText(I18n.tr("git.sync.working"))
            self._progress_label.setText(I18n.tr("git.sync.stage_preparing"))
        else:
            self._commit_push_btn.setText(I18n.tr("git.sync.commit_push"))
            self._progress_label.clear()

    def _on_progress(self, stage: str):
        """Worker 报告进度步骤，更新步骤标签。"""
        # stage -> 语言包 key 映射
        key_map = {
            "stage_status":  "git.sync.stage_status",
            "stage_add":     "git.sync.stage_add",
            "stage_commit":  "git.sync.stage_commit",
            "stage_push":    "git.sync.stage_push",
        }
        i18n_key = key_map.get(stage)
        if i18n_key:
            self._progress_label.setText(I18n.tr(i18n_key))

    def _refresh(self):
        self._repo = self._repo_edit.text().strip()
        if not self._repo:
            self._show_error(I18n.tr("git.sync.repo_empty"))
            self._table.setRowCount(0)
            self._update_count()
            return

        # 先清理旧线程
        self._stop_worker()
        self._set_busy(True)

        self._start_worker()
        # 通过信号投递到后台线程执行
        self._request_status.emit(self._repo)

    def _on_status_done(self, files: list):
        self._files = files
        self._set_busy(False)

        self._table.setRowCount(len(self._files))
        self._check_items.clear()
        for row, f in enumerate(self._files):
            # 第 0 列：复选框（默认全选）
            check_item = QTableWidgetItem()
            check_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            check_item.setCheckState(Qt.Checked)
            self._table.setItem(row, 0, check_item)
            self._check_items.append(check_item)

            # 第 1 列：状态
            status_item = QTableWidgetItem(f.status_label)
            color = _status_color(f)
            status_item.setForeground(QBrush(QColor(color)))
            status_item.setTextAlignment(Qt.AlignCenter)
            self._table.setItem(row, 1, status_item)

            # 第 2 列：路径
            path_item = QTableWidgetItem(f.path)
            path_item.setToolTip(f.path)
            self._table.setItem(row, 2, path_item)

        self._update_count()
        # 刷新完释放线程，下次操作重新创建
        self._stop_worker()

    def _on_status_error(self, err: str):
        self._files = []
        self._set_busy(False)
        self._table.setRowCount(0)
        self._update_count()
        self._show_error(I18n.tr("git.sync.status_failed", error=err))
        self._stop_worker()

    def _set_all_checks(self, state: Qt.CheckState):
        for item in self._check_items:
            item.setCheckState(state)
        self._update_count()

    def _update_count(self):
        selected = sum(1 for it in self._check_items if it.checkState() == Qt.Checked)
        total = len(self._files)
        self._count_label.setText(I18n.tr(
            "git.sync.count_selected", selected=selected, total=total
        ))

    # ------------------------------------------------------------------
    # 提交推送（异步）
    # ------------------------------------------------------------------
    def _selected_paths(self) -> list:
        """返回当前勾选文件用于暂存的路径（重命名取新路径）。"""
        paths = []
        for item, f in zip(self._check_items, self._files):
            if item.checkState() == Qt.Checked:
                paths.append(f.submit_path)
        return paths

    def _on_commit_push(self):
        files = self._selected_paths()
        if not files:
            QMessageBox.warning(
                self, I18n.tr("error.title"),
                I18n.tr("git.sync.no_files_selected"),
            )
            return

        msg = self._msg_edit.toPlainText().strip()
        if not msg:
            QMessageBox.warning(
                self, I18n.tr("error.title"),
                I18n.tr("git.sync.msg_empty"),
            )
            return

        self._stop_worker()
        self._set_busy(True)

        self._start_worker()
        self._request_commit_push.emit(self._repo, msg, files)

    def _on_commit_push_done(self):
        self._stop_worker()
        QMessageBox.information(
            self, I18n.tr("git.sync.title"),
            I18n.tr("git.sync.commit_success"),
        )
        # 成功后直接关闭当前窗口，不再刷新并重新展示同步界面。
        self.accept()

    def _on_commit_push_error(self, err: str):
        self._set_busy(False)
        self._show_error(I18n.tr("git.sync.commit_failed", error=err))
        self._stop_worker()

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def _show_error(self, text: str):
        QMessageBox.critical(self, I18n.tr("error.title"), text)


_active_sync_dialog = None


def open_repo_sync():
    """主界面与托盘共用的同步窗口；已打开时激活，关闭后再新建。"""
    global _active_sync_dialog
    if _active_sync_dialog is None:
        dialog = RepoSyncDialog()
        _active_sync_dialog = dialog

        def cleanup(*_args):
            global _active_sync_dialog
            if _active_sync_dialog is dialog:
                _active_sync_dialog = None
            dialog.deleteLater()

        dialog.finished.connect(cleanup)
    dialog = _active_sync_dialog
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
