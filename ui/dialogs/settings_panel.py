"""设置面板：6 组配置项（常规 / 编辑器 / 路径 / 语言 / AI / Git）。

以 QWidget 形式提供，供主窗口设置页嵌入；开机自启以注册表为唯一来源。
"""
import os
import sys

from PySide6.QtWidgets import (
    QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QCheckBox, QLineEdit, QPushButton, QRadioButton, QButtonGroup,
    QFileDialog, QComboBox, QLabel, QSpinBox, QMessageBox,
)

from config.settings import AppSettings
from config.i18n import I18n

APP_REG_NAME = "WorkRecordHub"

_AI_PRESETS = {
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "moonshot": ("https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    "ollama": ("http://localhost:11434/v1", "qwen2.5"),
}


class _NoWheelComboBox(QComboBox):
    """屏蔽滚轮切换，避免滚动设置页时误改选项。"""

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()


class _NoWheelSpinBox(QSpinBox):
    """屏蔽滚轮调整数值。"""

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()


# ---------------------------------------------------------------------------
# 开机自启：Windows 注册表 HKCU\...\Run
# ---------------------------------------------------------------------------
def set_auto_start(enabled: bool):
    """写入/删除 HKCU Run 注册表项。非 Windows 平台静默忽略。"""
    if sys.platform != "win32":
        return
    try:
        import winreg
        run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        if getattr(sys, "frozen", False):
            target = sys.executable
        else:
            target = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE)
        if enabled:
            winreg.SetValueEx(key, APP_REG_NAME, 0, winreg.REG_SZ, target)
        else:
            try:
                winreg.DeleteValue(key, APP_REG_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except OSError:
        pass


def is_auto_start_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_READ)
        winreg.QueryValueEx(key, APP_REG_NAME)
        winreg.CloseKey(key)
        return True
    except (FileNotFoundError, OSError):
        return False


def ensure_auto_start_path():
    """启动时调用：确保注册表 Run 项路径与当前 exe 一致。

    自启状态以注册表为唯一来源。若注册表里已存在 WorkRecordHub 项但路径
    与当前 exe 不符（exe 被移动/换目录/版本替换到新位置），则重写为
    当前路径，避免开机启动旧位置或失效文件。
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import winreg
        run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_READ)
        try:
            current_path, _ = winreg.QueryValueEx(key, APP_REG_NAME)
        except FileNotFoundError:
            current_path = None
        winreg.CloseKey(key)
        if current_path is not None and current_path != sys.executable:
            set_auto_start(True)
    except OSError:
        pass


class SettingsPanel(QWidget):
    """6 组配置项面板，供主窗口设置页直接嵌入。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._s = AppSettings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._tabs = QTabWidget()
        layout.addWidget(self._tabs)

        self._build_general_tab()
        self._build_editor_tab()
        self._build_paths_tab()
        self._build_language_tab()
        self._build_ai_tab()
        self._build_git_tab()

        self.load_values()

    # ------------------------------------------------------------------
    # Tab 构建
    # ------------------------------------------------------------------
    def _build_general_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        self.chk_auto_start = QCheckBox(I18n.tr("config.general.auto_start"))
        self.chk_check_update = QCheckBox(I18n.tr("config.general.check_update_on_start"))
        form.addRow(self.chk_auto_start)
        form.addRow(self.chk_check_update)

        self.chk_reminder = QCheckBox(I18n.tr("config.general.reminder"))
        form.addRow(self.chk_reminder)
        self.chk_auto_carry = QCheckBox(I18n.tr("config.general.auto_carry"))
        form.addRow(self.chk_auto_carry)

        self.ed_update_url = QLineEdit()
        self.ed_update_url.setPlaceholderText("https://.../version.json")
        form.addRow(I18n.tr("config.general.update_url"), self.ed_update_url)

        self.cmb_notify = QComboBox()
        self.cmb_notify.addItem(I18n.tr("config.notify.all"), "all")
        self.cmb_notify.addItem(I18n.tr("config.notify.errors_only"), "errors_only")
        self.cmb_notify.addItem(I18n.tr("config.notify.none"), "none")
        form.addRow(I18n.tr("config.general.notify_level"), self.cmb_notify)

        self._tabs.addTab(tab, I18n.tr("config.tab.general"))

    def _build_editor_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        self.ed_editor_path = QLineEdit()
        browse_btn = QPushButton(I18n.tr("config.editor.browse"))
        browse_btn.clicked.connect(lambda: self._pick_file(self.ed_editor_path, exe_filter=True))
        row = QHBoxLayout()
        row.addWidget(self.ed_editor_path)
        row.addWidget(browse_btn)
        form.addRow(I18n.tr("config.editor.path"), self._wrap(row))
        self.chk_auto_open = QCheckBox(I18n.tr("config.editor.auto_open"))
        form.addRow(self.chk_auto_open)
        self._tabs.addTab(tab, I18n.tr("config.tab.editor"))

    def _build_paths_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        self.ed_base = QLineEdit()
        self.ed_report_base = QLineEdit()
        self.ed_merge_base = QLineEdit()
        self.ed_git_repo = QLineEdit()
        self.ed_knowledge_base = QLineEdit()
        for label_key, widget in [
            ("config.paths.base", self.ed_base),
            ("config.paths.report_base", self.ed_report_base),
            ("config.paths.merge_base", self.ed_merge_base),
            ("config.paths.git_repo", self.ed_git_repo),
            ("config.paths.knowledge_base", self.ed_knowledge_base),
        ]:
            row = QHBoxLayout()
            row.addWidget(widget)
            b = QPushButton(I18n.tr("config.editor.browse"))
            b.clicked.connect(lambda _checked, w=widget: self._pick_dir(w))
            row.addWidget(b)
            form.addRow(I18n.tr(label_key), self._wrap(row))
        self._tabs.addTab(tab, I18n.tr("config.tab.paths"))

    def _build_language_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        self.lang_group = QButtonGroup(self)
        self.rb_zh = QRadioButton("中文")
        self.rb_en = QRadioButton("English")
        self.lang_group.addButton(self.rb_zh)
        self.lang_group.addButton(self.rb_en)
        row = QHBoxLayout()
        row.addWidget(self.rb_zh)
        row.addWidget(self.rb_en)
        row.addStretch()
        form.addRow(I18n.tr("config.language.label"), self._wrap(row))
        self._tabs.addTab(tab, I18n.tr("config.tab.language"))

    def _build_ai_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)

        self.cmb_ai_provider = _NoWheelComboBox()
        self.cmb_ai_provider.addItem(I18n.tr("config.ai.provider_custom"), "custom")
        for key, label in (
            ("deepseek", "DeepSeek"),
            ("openai", "OpenAI"),
            ("qwen", "通义千问 / Qwen"),
            ("moonshot", "Moonshot / Kimi"),
            ("ollama", "Ollama / LM Studio"),
        ):
            self.cmb_ai_provider.addItem(label, key)
        self.cmb_ai_provider.activated.connect(self._on_ai_preset)
        form.addRow(I18n.tr("config.ai.provider"), self.cmb_ai_provider)

        self.ed_ai_base_url = QLineEdit()
        self.ed_ai_base_url.setPlaceholderText("https://api.deepseek.com/v1")
        form.addRow(I18n.tr("config.ai.base_url"), self.ed_ai_base_url)

        self.ed_ai_api_key = QLineEdit()
        self.ed_ai_api_key.setEchoMode(QLineEdit.Password)
        self.ed_ai_api_key.setPlaceholderText("sk-...")
        form.addRow(I18n.tr("config.ai.api_key"), self.ed_ai_api_key)

        self.ed_ai_model = QLineEdit()
        self.ed_ai_model.setPlaceholderText("deepseek-chat")
        form.addRow(I18n.tr("config.ai.model"), self.ed_ai_model)

        self.spin_ai_timeout = _NoWheelSpinBox()
        self.spin_ai_timeout.setRange(10, 600)
        self.spin_ai_timeout.setSuffix(" s")
        form.addRow(I18n.tr("config.ai.timeout"), self.spin_ai_timeout)

        hint = QLabel(I18n.tr("config.ai.hint"))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        self._tabs.addTab(tab, I18n.tr("config.tab.ai"))

    def _on_ai_preset(self):
        provider = self.cmb_ai_provider.currentData()
        preset = _AI_PRESETS.get(provider)
        if not preset or provider == self._ai_provider:
            self._ai_provider = provider
            return

        reply = QMessageBox.question(
            self,
            I18n.tr("config.ai.switch_confirm_title"),
            I18n.tr("config.ai.switch_confirm"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            index = self.cmb_ai_provider.findData(self._ai_provider)
            self.cmb_ai_provider.blockSignals(True)
            self.cmb_ai_provider.setCurrentIndex(index)
            self.cmb_ai_provider.blockSignals(False)
            return

        self.ed_ai_base_url.setText(preset[0])
        self.ed_ai_model.setText(preset[1])
        self._ai_provider = provider

    def _build_git_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        self.ed_commit_tpl = QLineEdit()
        form.addRow(I18n.tr("config.git.commit_template"), self.ed_commit_tpl)
        self.btn_repo_sync = QPushButton(I18n.tr("config.git.open_sync"))
        self.btn_repo_sync.clicked.connect(self._open_repo_sync)
        form.addRow(self.btn_repo_sync)
        self._tabs.addTab(tab, I18n.tr("config.tab.git"))

    def _open_repo_sync(self):
        from ui.dialogs.git_sync_dialog import open_repo_sync
        open_repo_sync()

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------
    @staticmethod
    def _wrap(layout: QHBoxLayout) -> QWidget:
        w = QWidget()
        w.setLayout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        return w

    def _pick_file(self, line: QLineEdit, exe_filter: bool = False):
        flt = "Executable (*.exe);;All Files (*.*)" if exe_filter else "All Files (*.*)"
        path, _ = QFileDialog.getOpenFileName(self, I18n.tr("config.editor.browse"), "", flt)
        if path:
            line.setText(path)

    def _pick_dir(self, line: QLineEdit):
        path = QFileDialog.getExistingDirectory(self, I18n.tr("config.editor.browse"), "")
        if path:
            line.setText(path)

    # ------------------------------------------------------------------
    # 加载 / 保存
    # ------------------------------------------------------------------
    def load_values(self):
        s = self._s
        # 开机自启状态以注册表为准（唯一来源），不再读 config.json
        self.chk_auto_start.setChecked(is_auto_start_enabled())
        self.chk_check_update.setChecked(s.get("general.check_update_on_start", True))
        self.chk_reminder.setChecked(s.get("reminder.enabled", True))
        self.chk_auto_carry.setChecked(s.get("tasks.auto_carry_over", True))
        self.ed_update_url.setText(s.get("update.remote_url", ""))
        notify_idx = self.cmb_notify.findData(s.get("general.notify_level", "errors_only"))
        self.cmb_notify.setCurrentIndex(notify_idx if notify_idx >= 0 else 1)
        self.ed_editor_path.setText(s.get("editor.path", ""))
        self.chk_auto_open.setChecked(s.get("editor.auto_open", True))
        self.ed_base.setText(s.get("paths.base", ""))
        self.ed_report_base.setText(s.get("paths.report_base", ""))
        self.ed_merge_base.setText(s.get("paths.merge_base", ""))
        self.ed_git_repo.setText(s.get("paths.git_repo", ""))
        self.ed_knowledge_base.setText(s.get("paths.knowledge_base", ""))
        lang = s.get("language", "zh_CN")
        self.rb_zh.setChecked(lang == "zh_CN")
        self.rb_en.setChecked(lang == "en_US")
        provider_idx = self.cmb_ai_provider.findData(s.get("ai.provider", "deepseek"))
        self.cmb_ai_provider.setCurrentIndex(provider_idx if provider_idx >= 0 else 0)
        self._ai_provider = self.cmb_ai_provider.currentData()
        self.ed_ai_base_url.setText(s.get("ai.base_url", ""))
        self.ed_ai_api_key.setText(s.get("ai.api_key", ""))
        self.ed_ai_model.setText(s.get("ai.model", ""))
        self.spin_ai_timeout.setValue(s.get("ai.timeout", 120))
        self.ed_commit_tpl.setText(s.get("git.commit_template", ""))

    def save(self):
        """写回配置并同步开机自启注册表。"""
        s = self._s
        s.set("general.check_update_on_start", self.chk_check_update.isChecked())
        s.set("reminder.enabled", self.chk_reminder.isChecked())
        s.set("tasks.auto_carry_over", self.chk_auto_carry.isChecked())
        s.set("update.remote_url", self.ed_update_url.text().strip())
        s.set("general.notify_level", self.cmb_notify.currentData())
        s.set("editor.path", self.ed_editor_path.text())
        s.set("editor.auto_open", self.chk_auto_open.isChecked())
        s.set("paths.base", self.ed_base.text())
        s.set("paths.report_base", self.ed_report_base.text())
        s.set("paths.merge_base", self.ed_merge_base.text())
        s.set("paths.git_repo", self.ed_git_repo.text())
        s.set("paths.knowledge_base", self.ed_knowledge_base.text())
        s.set("language", "zh_CN" if self.rb_zh.isChecked() else "en_US")
        s.set("ai.provider", self.cmb_ai_provider.currentData())
        s.set("ai.base_url", self.ed_ai_base_url.text().strip())
        s.set("ai.api_key", self.ed_ai_api_key.text().strip())
        s.set("ai.model", self.ed_ai_model.text().strip())
        s.set("ai.timeout", self.spin_ai_timeout.value())
        s.set("git.commit_template", self.ed_commit_tpl.text())
        if not s.save():
            return False

        # 同步开机自启注册表
        set_auto_start(self.chk_auto_start.isChecked())
        return True
