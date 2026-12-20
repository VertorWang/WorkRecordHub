"""启动检查与托盘检查共用的安装器升级界面。"""
import re
import subprocess
import threading
import webbrowser

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox,
    QProgressBar, QPushButton, QVBoxLayout,
)

from config.i18n import I18n
from core.updater import DownloadCancelled, UpdateInfo, download_installer
from version import APP_NAME_ZH


class _DownloadWorker(QThread):
    """后台下载安装器，网络与文件操作不占用 UI 线程。"""
    progressed = Signal(int, int)
    completed = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, info: UpdateInfo, parent=None):
        super().__init__(parent)
        self._info = info
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def run(self):
        try:
            path = download_installer(
                self._info,
                progress_callback=self.progressed.emit,
                cancel_event=self._cancel_event,
            )
            self.completed.emit(path)
        except DownloadCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDownloadDialog(QDialog):
    """安装器下载进度；只有完整校验通过才以 Accepted 结束。"""

    def __init__(self, info: UpdateInfo, parent=None):
        super().__init__(parent)
        self.info = info
        self.installer_path = ""
        self.error = ""
        self.setWindowTitle(I18n.tr("updater.download_title"))
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        self._status = QLabel(I18n.tr("updater.downloading", version=info.version))
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        layout.addWidget(self._progress)
        self._size_label = QLabel("")
        layout.addWidget(self._size_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self._cancel_btn = QPushButton(I18n.tr("config.button.cancel"))
        self._cancel_btn.clicked.connect(self._cancel_download)
        buttons.addWidget(self._cancel_btn)
        layout.addLayout(buttons)

        self._worker = _DownloadWorker(info, self)
        self._worker.progressed.connect(self._on_progress)
        self._worker.completed.connect(self._on_completed)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.start()

    def _on_progress(self, received: int, total: int):
        if total > 0:
            self._progress.setRange(0, 100)
            self._progress.setValue(min(100, int(received * 100 / total)))
            self._size_label.setText(I18n.tr(
                "updater.download_progress",
                downloaded=f"{received / 1048576:.1f}",
                total=f"{total / 1048576:.1f}",
            ))
        else:
            self._progress.setRange(0, 0)
            self._size_label.setText(I18n.tr(
                "updater.download_progress_unknown",
                downloaded=f"{received / 1048576:.1f}",
            ))

    def _finish_worker(self):
        if self._worker.isRunning():
            self._worker.wait(3000)

    def _on_completed(self, path: str):
        self._finish_worker()
        self.installer_path = path
        self.accept()

    def _on_failed(self, error: str):
        self._finish_worker()
        self.error = error
        self.reject()

    def _on_cancelled(self):
        self._finish_worker()
        self.reject()

    def _cancel_download(self):
        if self._worker.isRunning():
            self._worker.cancel()
            self._cancel_btn.setEnabled(False)
            self._status.setText(I18n.tr("updater.cancelling"))
        else:
            self.reject()

    def closeEvent(self, event):
        if self._worker.isRunning():
            self._cancel_download()
            event.ignore()
            return
        super().closeEvent(event)


def _quit_for_update():
    """保存主窗口状态后退出，让安装器安全替换旧文件。"""
    app = QApplication.instance()
    for widget in app.topLevelWidgets():
        save_geometry = getattr(widget, "_save_geometry", None)
        if callable(save_geometry):
            save_geometry()
    app.quit()


def show_update_dialog(info: UpdateInfo, parent=None) -> bool:
    """提示新版本并执行下载；成功启动安装器后返回 True。"""
    msg = QMessageBox(parent)
    msg.setWindowTitle(APP_NAME_ZH)
    msg.setText(I18n.tr(
        "updater.new_version", version=info.version, changelog=info.changelog
    ))
    msg.setIcon(QMessageBox.Question)

    if not info.download_url:
        msg.addButton(QMessageBox.Ok)
        msg.exec()
        return False

    can_auto_install = bool(re.fullmatch(r"[0-9a-f]{64}", info.sha256 or ""))
    yes_text = I18n.tr("updater.install" if can_auto_install else "updater.download")
    yes = msg.addButton(yes_text, QMessageBox.AcceptRole)
    msg.addButton(I18n.tr("config.button.cancel"), QMessageBox.RejectRole)
    msg.exec()
    if msg.clickedButton() is not yes:
        return False

    # 兼容早期没有 SHA256 的更新元数据，但不自动执行未校验的安装器。
    if not can_auto_install:
        webbrowser.open(info.download_url)
        return False

    dialog = UpdateDownloadDialog(info, parent)
    if dialog.exec() != QDialog.Accepted:
        if dialog.error:
            QMessageBox.warning(
                parent, I18n.tr("error.title"),
                I18n.tr("updater.download_failed", error=dialog.error),
            )
        return False

    try:
        # 非静默安装：Inno 负责关闭旧程序、替换文件及安装后的启动。
        subprocess.Popen([dialog.installer_path, "/NORESTART"], close_fds=True)
    except OSError as exc:
        QMessageBox.warning(
            parent, I18n.tr("error.title"),
            I18n.tr("updater.launch_failed", error=str(exc)),
        )
        return False

    _quit_for_update()
    return True
