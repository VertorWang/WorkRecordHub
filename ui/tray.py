"""QSystemTrayIcon 子类，右键菜单（12 项）、hover 提示、操作调度。"""
import os
from datetime import date

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QIcon, QPixmap, QColor, QPainter
from PySide6.QtWidgets import QSystemTrayIcon, QMenu, QMessageBox, QFileDialog

from config.settings import AppSettings
from config.i18n import I18n
from version import get_version, APP_NAME_ZH
from core import note_ops
from core.weekly_ops import create_or_update_weekly
from core.merge_ops import merge_files
from core.migrate_ops import package_notes, default_zip_name
from core.updater import check_update
from core.logger import get_logger
from ui.dialogs.update_dialog import show_update_dialog
from ui import icons

_log = get_logger(__name__)


class TrayIcon(QSystemTrayIcon):
    """托盘图标主入口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._s = AppSettings()
        self._today = date.today()
        self._created_today = 0
        self._last_reminder_date = ""
        self._main_window = None

        self.setIcon(self._make_icon())
        self._refresh_tooltip()
        self._build_menu()

        # 任务变化时同步托盘提示（页面里改任务也会更新）
        from services.task_service import TaskService
        TaskService.instance().changed.connect(self._refresh_tooltip)

        # 激活（单击/双击）行为：打开主窗口
        self.activated.connect(self._on_activated)

    # ------------------------------------------------------------------
    # 图标 / 提示
    # ------------------------------------------------------------------
    @staticmethod
    def _make_icon() -> QIcon:
        """应用图标（与主窗口保持一致）。"""
        return icons.app_logo(64)

    def _refresh_tooltip(self):
        from core.task_manager import get_task_stats, stats_summary_text
        stats = get_task_stats()
        stats_text = stats_summary_text(stats, I18n.current_lang())
        tip = I18n.tr("tray.tooltip", version=get_version(), count=self._created_today)
        tip += "\n" + stats_text
        self.setToolTip(tip)

    # ------------------------------------------------------------------
    # 主窗口
    # ------------------------------------------------------------------
    def attach_main_window(self, window):
        """由入口创建主窗口后挂载，托盘作为快捷入口。"""
        self._main_window = window
        window.settings_saved.connect(self._on_settings_saved)

    def open_main_window(self, page=None):
        """打开主窗口；page 为空时停留在上次页面。"""
        if self._main_window is None:
            from ui.shell import MainWindow
            self.attach_main_window(MainWindow())
        self._main_window.show_and_activate(page if isinstance(page, str) else None)

    def _on_settings_saved(self):
        """设置页保存后刷新语言与托盘菜单。"""
        I18n.reload()
        self._build_menu()
        self._refresh_tooltip()

    def _tick_new_day(self):
        """跨天时重置今日计数。"""
        today = date.today()
        if today != self._today:
            self._today = today
            self._created_today = 0
            self._refresh_tooltip()
            self.check_weekly_carry()

    def _notify(self, title: str, message: str, success: bool = True, force: bool = False):
        """弹出托盘气泡通知。

        级别由配置 general.notify_level 控制:
          all          - 成功 / 失败都提示
          errors_only  - 仅失败提示（默认，避免每次操作都弹窗）
          none         - 完全静默
        force=True 时忽略 notify_level（用于到期提醒等必须送达的消息）。
        """
        level = self._s.get("general.notify_level", "errors_only")
        if not force and (level == "none" or (level == "errors_only" and success)):
            return
        qlevel = QSystemTrayIcon.Information if success else QSystemTrayIcon.Warning
        self.showMessage(title, message, qlevel, 3000)

    def check_weekly_carry(self):
        """每周首次运行自动继承上周未完成任务，并只提示一次。"""
        try:
            from services.task_service import TaskService
            count = TaskService.instance().auto_carry_current_week()
            if count:
                self._notify(
                    I18n.tr("app.title"),
                    I18n.tr("tray.notify.carry_success", count=count),
                    force=True,
                )
        except Exception:
            _log.exception("自动继承上周任务失败")

    def check_reminders(self):
        """检查临期任务与周报；同一天只提醒一次。"""
        self._tick_new_day()
        if not self._s.get("reminder.enabled", True):
            return
        today = date.today().isoformat()
        if self._last_reminder_date == today:
            return
        try:
            from core.reminder import due_tasks, weekly_due
            from services import reminder_service
            lines = []
            due = [item for item in due_tasks()
                   if not reminder_service.is_snoozed(item[0])]
            if due:
                lines.append(I18n.tr("reminder.due_header"))
                for name, deadline, days_left in due[:5]:
                    if days_left < 0:
                        lines.append(I18n.tr("reminder.due_overdue", name=name,
                                             deadline=deadline, days=-days_left))
                    else:
                        lines.append(I18n.tr("reminder.due_item", name=name,
                                             deadline=deadline, days=days_left))
            if weekly_due():
                lines.append(I18n.tr("reminder.weekly"))
            if not lines:
                return
            self._notify(APP_NAME_ZH, "\n".join(lines), force=True)
            self._last_reminder_date = today
        except Exception:
            _log.exception("提醒检查失败")

    def _open_note(self, path: str, force: bool = False):
        """按配置打开笔记；编辑器未配置时提示并打开设置。"""
        if not force and not self._s.get("editor.auto_open", True):
            return
        if note_ops.open_in_editor(path):
            return
        self._notify(I18n.tr("error.title"),
                     I18n.tr("editor.not_configured"), success=False)
        self._on_settings()

    def _confirm(self, message: str) -> bool:
        """二次确认对话框（默认否）。"""
        return QMessageBox.question(
            None, I18n.tr("app.title"), message,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes

    # ------------------------------------------------------------------
    # 菜单
    # ------------------------------------------------------------------
    @staticmethod
    def _make_emoji_icon(emoji: str, size: int = 16) -> QIcon:
        """将 emoji 渲染为 QIcon（Windows 上使用 Segoe UI Emoji 以获得彩色显示）。"""
        pix = QPixmap(size, size)
        pix.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pix)
        font = painter.font()
        # Windows 彩色 emoji 字体；缺失时 Qt 自动回退到默认字体
        font.setFamilies(["Segoe UI Emoji", "Segoe UI Symbol", "Apple Color Emoji", "Noto Color Emoji"])
        font.setPointSize(int(size * 0.75))
        painter.setFont(font)
        painter.drawText(pix.rect(), 0x84, emoji)  # AlignCenter
        painter.end()
        return QIcon(pix)

    def _build_menu(self):
        menu = QMenu()

        def add_action(text_key, slot, shortcut=None, emoji=None, target_menu=None):
            m = target_menu or menu
            act = QAction(I18n.tr(text_key), m)
            if emoji:
                act.setIcon(self._make_emoji_icon(emoji))
            if shortcut:
                act.setShortcut(shortcut)
            act.triggered.connect(slot)
            m.addAction(act)
            return act

        add_action("tray.menu.open_app", self.open_main_window, emoji="🏠")
        add_action("tray.menu.quick_add", self._on_quick_add, emoji="➕")
        add_action("tray.menu.reminders", self._on_reminders, emoji="🔔")
        menu.addSeparator()

        add_action("tray.menu.daily", self._on_daily, emoji="📝")
        add_action("tray.menu.weekly", self._on_weekly, emoji="📊")
        add_action("tray.menu.meeting", self._on_meeting, emoji="📋")
        add_action("tray.menu.bug", self._on_bug, emoji="🐛")
        add_action("tray.menu.project", self._on_project, emoji="📁")

        # 任务管理子菜单
        task_menu = menu.addMenu(self._make_emoji_icon("✅"), I18n.tr("tray.menu.task_submenu"))
        add_action("tray.menu.task_new", self._on_task, emoji="✅", target_menu=task_menu)
        add_action("tray.menu.task_view", self._on_task_view, emoji="👁", target_menu=task_menu)
        add_action("tray.menu.task_local_view", self._on_task_local_view, emoji="📄", target_menu=task_menu)
        task_menu.addSeparator()
        add_action("tray.menu.task_add", self._on_task_add, emoji="➕", target_menu=task_menu)
        add_action("tray.menu.task_update", self._on_task_update, emoji="✏️", target_menu=task_menu)
        add_action("tray.menu.task_finish", self._on_task_finish, emoji="🏁", target_menu=task_menu)

        # 知识管理子菜单
        kb_menu = menu.addMenu(self._make_emoji_icon("📚"), I18n.tr("tray.menu.knowledge_submenu"))
        add_action("tray.menu.knowledge_new", self._on_knowledge_new, emoji="➕", target_menu=kb_menu)
        add_action("tray.menu.knowledge_browse", self._on_knowledge_browse, emoji="🗂", target_menu=kb_menu)

        menu.addSeparator()
        add_action("tray.menu.search", self._on_search, emoji="🔍")
        add_action("tray.menu.publish", self._on_publish, emoji="📤")
        add_action("tray.menu.merge", self._on_merge, emoji="🔀")
        add_action("tray.menu.migrate", self._on_migrate, emoji="📦")
        add_action("tray.menu.restore", self._on_restore, emoji="📥")
        add_action("tray.menu.sync", self._on_sync, emoji="🔁")
        menu.addSeparator()
        add_action("tray.menu.about", self._on_about, emoji="ℹ️")
        add_action("tray.menu.check_update", self._on_check_update, emoji="🔄")
        add_action("tray.menu.settings", self._on_settings, emoji="⚙️")
        menu.addSeparator()
        add_action("tray.menu.exit", self._on_exit, emoji="❌")

        self.setContextMenu(menu)

    def _on_activated(self, reason):
        # 单击 / 双击托盘图标都打开主窗口
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.open_main_window()

    # ------------------------------------------------------------------
    # 槽：笔记创建
    # ------------------------------------------------------------------
    def _create_note(self, note_type: str, success_key: str):
        self._tick_new_day()
        try:
            path = note_ops.create_note(note_type)
            self._sync_pages()
            self._open_note(path)
            self._created_today += 1
            self._refresh_tooltip()
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr(success_key, name=os.path.basename(path)))
        except Exception as e:
            self._notify(I18n.tr("error.title"),
                         I18n.tr("note.create.failed", error=str(e)), success=False)

    def _on_daily(self):    self._create_note("daily", "note.daily.created")
    def _on_weekly(self):
        # 周报必须经过 create_or_update_weekly，才会把所选周日报汇总到 Daily Summary。
        # 不能走 _create_note("weekly")，那条路径只创建空文件、不收集日报。
        self._tick_new_day()
        from ui.dialogs.weekly_dialogs import pick_week
        target = pick_week(ok_text_key="weekly.pick.ok_create")
        if target is None:
            return
        try:
            path = create_or_update_weekly(target)
            self._sync_pages()
            self._open_note(path)
            self._created_today += 1
            self._refresh_tooltip()
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr("note.weekly.created", name=os.path.basename(path)))
        except Exception as e:
            self._notify(I18n.tr("error.title"),
                         I18n.tr("note.create.failed", error=str(e)), success=False)
    def _on_meeting(self): self._create_note("meeting", "note.meeting.created")
    def _on_bug(self):     self._create_note("bug", "note.bug.created")
    def _on_project(self): self._create_note("project", "note.project.created")
    def _on_task(self):    self._create_note("task", "note.task.created")

    # ------------------------------------------------------------------
    # 槽：任务管理
    # ------------------------------------------------------------------
    def _sync_pages(self):
        """外部写入（旧对话框、托盘菜单）后通知页面刷新，避免页面停留在旧数据。"""
        from services.task_service import TaskService
        TaskService.instance().reload()

    def _on_task_view(self):
        """查看任务：与主界面共用任务页，不维护第二套任务表格。"""
        self.open_main_window("tasks")

    def _on_task_local_view(self):
        """本地查看任务：用配置的编辑器（Typora）打开 Task 文件。"""
        from core.task_manager import current_week_task_path
        path = current_week_task_path()
        if not os.path.exists(path):
            # 文件不存在，先创建
            note_ops.create_note("task")
            self._sync_pages()
            path = current_week_task_path()
        self._open_note(path, force=True)

    def _on_quick_add(self):
        """快速添加：一行输入 + 日期解析，回车即写入。"""
        from ui.quick_add import run_quick_add
        if run_quick_add(None):
            self._refresh_tooltip()

    def _on_reminders(self):
        """打开提醒中心。"""
        self.open_main_window("reminders")

    def _on_task_add(self):
        """添加任务：UI 表单（含日历）。"""
        from ui.dialogs.task_dialogs import open_add_task
        if open_add_task():
            self._refresh_tooltip()
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr("task.viewer.add") + " " + I18n.tr("notification.success"))

    def _on_task_update(self):
        """更新任务：UI 表单。"""
        from ui.dialogs.task_dialogs import open_update_task
        if open_update_task():
            self._refresh_tooltip()

    def _on_task_finish(self):
        """结束任务：标记为已完成。"""
        from ui.dialogs.task_dialogs import open_finish_task
        if open_finish_task():
            self._refresh_tooltip()
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr("task.viewer.finish") + " " + I18n.tr("notification.success"))

    # ------------------------------------------------------------------
    # 槽：知识管理
    # ------------------------------------------------------------------
    def _on_knowledge_new(self):
        """新建知识：输入名称创建 md 文档，并登记索引。"""
        from ui.dialogs.knowledge_dialogs import open_create_knowledge
        path = open_create_knowledge()
        if path:
            self._sync_pages()
            self._created_today += 1
            self._refresh_tooltip()
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr("knowledge.created", name=os.path.basename(path)))

    def _on_knowledge_browse(self):
        """打开 / 管理知识：浏览知识列表。"""
        from ui.dialogs.knowledge_dialogs import open_knowledge_browser
        open_knowledge_browser(mode="manage")
        self._sync_pages()

    # ------------------------------------------------------------------
    # 槽：搜索 / 周报发布
    # ------------------------------------------------------------------
    def _on_search(self):
        """搜索与主界面共用搜索页。"""
        self.open_main_window("search")

    def _on_publish(self):
        """发布与主界面共用发布页，不再单独实现一套发布流程。"""
        self.open_main_window("publish")

    # ------------------------------------------------------------------
    # 槽：合并文件
    # ------------------------------------------------------------------
    def _on_merge(self):
        self._tick_new_day()
        files, _ = QFileDialog.getOpenFileNames(
            None, I18n.tr("merge.select_files"), "", "Markdown (*.md);;All Files (*.*)"
        )
        if not files:
            return
        try:
            out_path = merge_files(files)
            self._open_note(out_path)
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr("merge.success", count=len(files),
                                 name=os.path.basename(out_path)))
        except Exception as e:
            self._notify(I18n.tr("error.title"),
                         I18n.tr("merge.failed", error=str(e)), success=False)

    # ------------------------------------------------------------------
    # 槽：打包迁移
    # ------------------------------------------------------------------
    def _on_migrate(self):
        self._tick_new_day()
        # 默认保存位置：merge_base 的父目录；否则用 Documents
        merge_base = AppSettings().get("paths.merge_base", "") or ""
        if merge_base:
            default_dir = os.path.dirname(os.path.abspath(merge_base))
        else:
            default_dir = os.path.join(os.path.expanduser("~"), "Documents")
        default_path = os.path.join(default_dir, default_zip_name())

        out_path, _ = QFileDialog.getSaveFileName(
            None, I18n.tr("migrate.select_save"), default_path, "Zip (*.zip)"
        )
        if not out_path:
            return
        if not out_path.lower().endswith(".zip"):
            out_path += ".zip"

        try:
            result_path, count = package_notes(out_path)
            if count == 0:
                # 没文件可打包：清理空 zip 并提示
                try:
                    os.remove(result_path)
                except OSError:
                    pass
                self._notify(I18n.tr("error.title"),
                             I18n.tr("migrate.no_files"), success=False)
                return
            self._notify(I18n.tr("note.create.success"),
                         I18n.tr("migrate.success", count=count,
                                 name=os.path.basename(result_path)))
        except Exception as e:
            _log.exception("打包迁移失败")
            self._notify(I18n.tr("error.title"),
                         I18n.tr("migrate.failed", error=str(e)), success=False)

    def _on_restore(self):
        """从备份恢复：与主界面共用恢复页。"""
        self.open_main_window("restore")

    # ------------------------------------------------------------------
    # 槽：仓库同步
    # ------------------------------------------------------------------
    def _on_sync(self):
        from ui.dialogs.git_sync_dialog import open_repo_sync
        open_repo_sync()

    # ------------------------------------------------------------------
    # 槽：关于
    # ------------------------------------------------------------------
    def _on_about(self):
        from ui.dialogs.about_dialog import AboutDialog
        dlg = AboutDialog()
        dlg.exec()

    # ------------------------------------------------------------------
    # 槽：检查更新
    # ------------------------------------------------------------------
    def _on_check_update(self):
        if not self._s.get("update.remote_url", ""):
            self._notify(I18n.tr("error.title"),
                         I18n.tr("updater.url_not_configured"), success=False)
            return
        self._notify(I18n.tr("app.title"), I18n.tr("updater.checking"))
        try:
            info = check_update()
            if not info.has_update:
                self._notify(I18n.tr("app.title"),
                             I18n.tr("updater.no_update", version=info.version))
                return
            show_update_dialog(info)
        except Exception as e:
            _log.exception("检查更新失败")
            self._notify(I18n.tr("error.title"),
                         I18n.tr("updater.error", error=str(e)), success=False)

    # ------------------------------------------------------------------
    # 槽：设置 / 退出
    # ------------------------------------------------------------------
    def _on_settings(self):
        """设置：打开主窗口的设置页。"""
        self.open_main_window("settings")

    def _on_exit(self):
        reply = QMessageBox.question(
            None, I18n.tr("app.exit_title"), I18n.tr("app.exit_confirm"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            from PySide6.QtWidgets import QApplication
            if self._main_window is not None:
                self._main_window._save_geometry()
            QApplication.quit()
