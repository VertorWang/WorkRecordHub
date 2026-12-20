"""入口：单实例保护(QSharedMemory)，创建 App + TrayIcon，启动更新检查。"""
import os
import sys

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QKeySequence, QShortcut

from config.settings import AppSettings
from config.i18n import I18n
from core.logger import setup_logging, get_logger
from ui.tray import TrayIcon
from ui.dialogs.update_dialog import show_update_dialog
from version import get_version, APP_NAME_ZH

_log = get_logger(__name__)

SHARED_MEM_KEY = "WorkRecordHub_SingleInstance_v1"


class _UpdateWorker(QThread):
    """后台线程执行 HTTP 更新检查，避免阻塞 UI。"""
    result = Signal(object)  # UpdateInfo
    failed = Signal(str)

    def run(self):
        try:
            from core.updater import check_update
            self.result.emit(check_update())
        except Exception as e:
            self.failed.emit(str(e))


def _set_app_icon(app: QApplication):
    """为 QApplication 设置窗口图标（任务栏/标题栏可见时使用）。"""
    from ui.icons import app_logo
    app.setWindowIcon(app_logo(64))


def _start_update_check(tray: TrayIcon):
    """异步启动更新检查（后台线程）。"""
    worker = _UpdateWorker()

    def on_result(info):
        if info.has_update:
            show_update_dialog(info)

    def on_failed(err):
        # 启动时的更新检查失败不打断用户，只记日志
        _log.warning("启动检查更新失败: %s", err)

    worker.result.connect(on_result)
    worker.failed.connect(on_failed)
    # 保持 worker 引用避免被 GC（直到线程结束）
    tray._update_worker = worker
    worker.start()


def _run_auto_backup():
    """启动后延迟执行每日自动备份（失败只记日志，不影响使用）。"""
    try:
        from core.migrate_ops import auto_backup
        auto_backup()
    except Exception:
        _log.exception("自动备份失败")


def _load_qt_translator(app: QApplication, lang: str):
    """加载 Qt 内置控件文案的翻译（右键菜单、日历、标准按钮等）。

    这些文字不在 resources/locales/*.json 里，由 Qt 自带的 qt_<lang>.qm 提供。
    onedir 打包后位于 <exe 目录>/_internal/PySide6/translations。
    加载失败静默跳过，不影响启动。
    """
    try:
        from PySide6.QtCore import QTranslator, QLibraryInfo

        dirs = [QLibraryInfo.path(QLibraryInfo.TranslationsPath)]
        if getattr(sys, "frozen", False):
            dirs.append(os.path.join(
                os.path.dirname(sys.executable), "_internal", "PySide6", "translations"
            ))

        translator = QTranslator(app)
        for name in (f"qt_{lang}", lang.split("_")[0]):
            for base in dirs:
                if translator.load(name, base):
                    app.installTranslator(translator)
                    app._qt_translator = translator  # 持有引用，避免被 GC
                    return
    except Exception:
        _log.exception("加载 Qt 内置翻译失败")


def main():
    setup_logging()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)  # 托盘应用：关闭窗口不退出
    app.setApplicationName(APP_NAME_ZH)

    # 单实例保护
    from PySide6.QtCore import QSharedMemory
    shm = QSharedMemory(SHARED_MEM_KEY)
    if not shm.create(1):
        QMessageBox.warning(None, APP_NAME_ZH,
                             I18n.tr("single_instance.running"))
        sys.exit(0)

    # 加载语言
    settings = AppSettings()
    lang = settings.get("language", "zh_CN")
    I18n.load_fallback("zh_CN")
    I18n.set_language(lang)

    # 主题与基础字体（必须在创建任何窗口之前）
    from ui.theme import init_theme
    init_theme(app, settings)
    _set_app_icon(app)

    # Qt 内置控件（右键菜单、日历等）的框架文案，跟随界面语言
    _load_qt_translator(app, lang)

    # 创建托盘与主窗口（主窗口先隐藏，托盘作为快捷入口）
    tray = TrayIcon()
    from ui.shell import MainWindow
    window = MainWindow()
    tray.attach_main_window(window)
    tray.show()
    app._tray = tray  # 供主窗口刷新托盘提示等场景取用

    # 应用内快捷键：Ctrl+Shift+W 唤起主窗口
    shortcut = QShortcut(QKeySequence("Ctrl+Shift+W"), window)
    shortcut.setContext(Qt.ApplicationShortcut)
    shortcut.activated.connect(tray.open_main_window)
    app._main_window_shortcut = shortcut

    # 对齐开机自启注册表路径（exe 换位置后自动修正）
    try:
        from ui.dialogs.settings_panel import ensure_auto_start_path
        ensure_auto_start_path()
    except Exception:
        _log.exception("对齐开机自启路径失败")

    # 控制台反馈 + 托盘启动通知，让用户知道应用已运行
    version = get_version()
    print(f"[{APP_NAME_ZH}] v{version} 已启动，驻留系统托盘。", flush=True)
    print("单击托盘图标或按 Ctrl+Shift+W 打开主窗口，右键菜单可快速操作。", flush=True)
    tray._notify(
        APP_NAME_ZH,
        I18n.tr("tray.tooltip", version=version, count=0),
    )

    # 新一周首次启动时继承上周未完成任务
    QTimer.singleShot(100, tray.check_weekly_carry)

    # 首次运行新界面时展示一次主窗口；之后按设置决定是否自动打开
    if (settings.get("ui.open_on_start", False)
            or not settings.get("ui.window.geometry", "")):
        QTimer.singleShot(700, lambda: tray.open_main_window("today"))

    # 启动时检查更新（异步，不阻塞 UI）；未配置更新地址则跳过
    if (settings.get("general.check_update_on_start", True)
            and settings.get("update.remote_url", "")):
        QTimer.singleShot(800, lambda: _start_update_check(tray))

    # 每日自动备份（延迟执行，避免拖慢启动）
    QTimer.singleShot(3000, _run_auto_backup)

    # 到期任务 / 周报提醒：每小时检查一次，同一天只提醒一次
    reminder_timer = QTimer()
    reminder_timer.timeout.connect(tray.check_reminders)
    reminder_timer.start(60 * 60 * 1000)
    tray._reminder_timer = reminder_timer  # 持有引用，避免被回收
    QTimer.singleShot(5000, tray.check_reminders)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
