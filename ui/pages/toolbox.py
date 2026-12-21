"""工具箱页：代码清理与文件 Hash 计算。"""
import os
import re

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
    QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from core import toolbox_ops
from ui.components import Card, PageHeader, show_toast

_HASH_ALGORITHMS = [
    ("md5", "MD5"),
    ("sha1", "SHA-1"),
    ("sha256", "SHA-256"),
    ("sha384", "SHA-384"),
    ("sha512", "SHA-512"),
    ("sha3_256", "SHA3-256"),
    ("blake2b", "BLAKE2b"),
    ("blake2s", "BLAKE2s"),
]
_ALGO_LABELS = dict(_HASH_ALGORITHMS)


def _format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class _ExcludeDialog(QDialog):
    """文件树勾选对话框：取消勾选的文件或文件夹不参与清理，默认全选。"""

    def __init__(self, root: str, candidates: list, excluded, parent=None):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("toolbox.clean.exclude_title"))
        self.resize(560, 460)
        self._root = root
        self._updating = False
        self._excluded_keys = {
            os.path.normcase(os.path.abspath(p)) for p in (excluded or ()) if p
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        hint = QLabel(I18n.tr("toolbox.clean.exclude_hint"))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setMinimumHeight(260)
        self.tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.tree, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        select_all = QPushButton(I18n.tr("toolbox.clean.exclude_select_all"))
        select_all.clicked.connect(lambda: self._set_all(Qt.Checked))
        buttons.addWidget(select_all)
        select_none = QPushButton(I18n.tr("toolbox.clean.exclude_select_none"))
        select_none.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        buttons.addWidget(select_none)
        buttons.addStretch()
        cancel = QPushButton(I18n.tr("config.button.cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = QPushButton(I18n.tr("toolbox.clean.exclude_ok"))
        ok.setProperty("role", "primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

        self._build_tree(candidates)

    def _is_excluded(self, path: str) -> bool:
        current = os.path.abspath(path)
        root_abs = os.path.abspath(self._root)
        while True:
            if os.path.normcase(current) in self._excluded_keys:
                return True
            if os.path.normcase(current) == os.path.normcase(root_abs):
                break
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        return False

    def _build_tree(self, candidates: list):
        self.tree.blockSignals(True)
        root_item = QTreeWidgetItem([self._root])
        root_item.setData(0, Qt.UserRole, os.path.abspath(self._root))
        root_item.setFlags(root_item.flags() | Qt.ItemIsUserCheckable)
        root_item.setCheckState(0, Qt.Checked)
        self.tree.addTopLevelItem(root_item)

        folder_items = {}
        for path in sorted(candidates):
            rel = os.path.relpath(path, self._root)
            parts = rel.split(os.sep)
            parent_item = root_item
            current_rel = ""
            for part in parts[:-1]:
                current_rel = (
                    os.path.join(current_rel, part) if current_rel else part
                )
                if current_rel not in folder_items:
                    folder_item = QTreeWidgetItem([part])
                    folder_item.setData(
                        0, Qt.UserRole, os.path.join(self._root, current_rel)
                    )
                    folder_item.setFlags(
                        folder_item.flags() | Qt.ItemIsUserCheckable
                    )
                    folder_item.setCheckState(0, Qt.Checked)
                    parent_item.addChild(folder_item)
                    folder_items[current_rel] = folder_item
                parent_item = folder_items[current_rel]
            file_item = QTreeWidgetItem([parts[-1]])
            file_item.setData(0, Qt.UserRole, path)
            file_item.setFlags(file_item.flags() | Qt.ItemIsUserCheckable)
            file_item.setCheckState(
                0, Qt.Unchecked if self._is_excluded(path) else Qt.Checked
            )
            parent_item.addChild(file_item)

        self._refresh_states(root_item)
        if len(candidates) <= 200:
            self.tree.expandAll()
        else:
            self.tree.expandToDepth(1)
        self.tree.blockSignals(False)

    def _refresh_states(self, item):
        if item.childCount() == 0:
            return
        states = set()
        for i in range(item.childCount()):
            child = item.child(i)
            self._refresh_states(child)
            states.add(child.checkState(0))
        if states == {Qt.Checked}:
            item.setCheckState(0, Qt.Checked)
        elif states == {Qt.Unchecked}:
            item.setCheckState(0, Qt.Unchecked)
        else:
            item.setCheckState(0, Qt.PartiallyChecked)

    def _set_subtree(self, item, state):
        item.setCheckState(0, state)
        for i in range(item.childCount()):
            self._set_subtree(item.child(i), state)

    def _on_item_changed(self, item, _column):
        if self._updating:
            return
        self._updating = True
        state = item.checkState(0)
        if state == Qt.PartiallyChecked:
            state = Qt.Checked
            item.setCheckState(0, state)
        self._set_subtree(item, state)
        parent = item.parent()
        while parent is not None:
            states = {
                parent.child(i).checkState(0)
                for i in range(parent.childCount())
            }
            if states == {Qt.Checked}:
                parent.setCheckState(0, Qt.Checked)
            elif states == {Qt.Unchecked}:
                parent.setCheckState(0, Qt.Unchecked)
            else:
                parent.setCheckState(0, Qt.PartiallyChecked)
            parent = parent.parent()
        self._updating = False

    def _set_all(self, state):
        root = self.tree.topLevelItem(0)
        if root is None:
            return
        self._updating = True
        self._set_subtree(root, state)
        self._updating = False

    def excluded_paths(self) -> list:
        result = []

        def walk(item):
            if item.checkState(0) == Qt.Unchecked:
                path = item.data(0, Qt.UserRole)
                if path:
                    result.append(path)
                return
            for i in range(item.childCount()):
                walk(item.child(i))

        root = self.tree.topLevelItem(0)
        if root is not None:
            walk(root)
        return result


class _CleanWorker(QThread):
    """后台扫描并（可选）清理文件，避免阻塞界面。"""

    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, root: str, mode: str, pattern: str, recursive: bool,
                 strip_trailing: bool, replace_tabs: bool, tab_width: int,
                 write: bool, excluded=None):
        super().__init__()
        self._root = root
        self._mode = mode
        self._pattern = pattern
        self._recursive = recursive
        self._strip_trailing = strip_trailing
        self._replace_tabs = replace_tabs
        self._tab_width = tab_width
        self._write = write
        self._excluded = list(excluded or ())

    def run(self):
        try:
            paths = toolbox_ops.collect_files(
                self._root, self._mode, self._pattern, self._recursive,
                excluded=self._excluded,
            )
            results = toolbox_ops.clean_files(
                paths,
                strip_trailing=self._strip_trailing,
                replace_tabs=self._replace_tabs,
                tab_width=self._tab_width,
                write=self._write,
                progress=self.progress.emit,
            )
            self.done.emit({"root": self._root, "results": results})
        except Exception as exc:
            self.failed.emit(str(exc))


class _HashWorker(QThread):
    """后台计算文件 Hash。"""

    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, paths: list, algorithm: str):
        super().__init__()
        self._paths = paths
        self._algorithm = algorithm

    def run(self):
        try:
            results = toolbox_ops.hash_files(
                self._paths, self._algorithm, progress=self.progress.emit
            )
            self.done.emit({"algorithm": self._algorithm, "results": results})
        except Exception as exc:
            self.failed.emit(str(exc))


class _CleanTab(QWidget):
    """代码清理：按匹配规则扫描文件夹，清理行末空白并将 TAB 替换为空格。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker = None
        self._phase = ""
        self._pending = None
        self._excluded = set()
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 16, 0, 0)
        root.setSpacing(16)

        target = Card(I18n.tr("toolbox.clean.target_title"))
        target.body.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)

        grid.addWidget(QLabel(I18n.tr("toolbox.clean.folder")), 0, 0)
        self.folder_edit = QLineEdit()
        self.folder_edit.setMinimumHeight(32)
        self.folder_edit.setPlaceholderText(I18n.tr("toolbox.clean.folder_placeholder"))
        grid.addWidget(self.folder_edit, 0, 1)
        self.browse_btn = QPushButton(I18n.tr("toolbox.clean.browse"))
        self.browse_btn.setMinimumHeight(32)
        self.browse_btn.clicked.connect(self._browse_folder)
        grid.addWidget(self.browse_btn, 0, 2)

        grid.addWidget(QLabel(I18n.tr("toolbox.clean.mode")), 1, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.setMinimumHeight(32)
        for mode in toolbox_ops.MATCH_MODES:
            self.mode_combo.addItem(I18n.tr(f"toolbox.clean.mode.{mode}"), mode)
        self.mode_combo.setMaximumWidth(320)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        grid.addWidget(self.mode_combo, 1, 1)

        grid.addWidget(QLabel(I18n.tr("toolbox.clean.pattern")), 2, 0)
        self.pattern_edit = QLineEdit()
        self.pattern_edit.setMinimumHeight(32)
        self.pattern_edit.setText(".c .h .s")
        grid.addWidget(self.pattern_edit, 2, 1, 1, 2)

        self.recursive_chk = QCheckBox(I18n.tr("toolbox.clean.recursive"))
        self.recursive_chk.setChecked(True)
        grid.addWidget(self.recursive_chk, 3, 1)

        grid.addWidget(QLabel(I18n.tr("toolbox.clean.exclude")), 4, 0)
        exclude_row = QHBoxLayout()
        exclude_row.setSpacing(8)
        self.exclude_btn = QPushButton(I18n.tr("toolbox.clean.exclude_button"))
        self.exclude_btn.setMinimumHeight(32)
        self.exclude_btn.clicked.connect(self._choose_exclusions)
        exclude_row.addWidget(self.exclude_btn)
        self.exclude_label = QLabel()
        self.exclude_label.setObjectName("Muted")
        exclude_row.addWidget(self.exclude_label, 1)
        grid.addLayout(exclude_row, 4, 1, 1, 2)
        target.body.addLayout(grid)
        root.addWidget(target)

        self.folder_edit.textChanged.connect(self._on_folder_text_changed)
        self._update_excluded_label()

        options = Card(I18n.tr("toolbox.clean.options_title"))
        options.body.setSpacing(10)
        self.strip_chk = QCheckBox(I18n.tr("toolbox.clean.strip_trailing"))
        self.strip_chk.setChecked(True)
        options.body.addWidget(self.strip_chk)
        self.replace_chk = QCheckBox(I18n.tr("toolbox.clean.replace_tabs"))
        self.replace_chk.setChecked(True)
        self.replace_chk.toggled.connect(self._on_replace_toggled)
        options.body.addWidget(self.replace_chk)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(8)
        tab_row.addWidget(QLabel(I18n.tr("toolbox.clean.tab_width")))
        self.tab_width_combo = QComboBox()
        self.tab_width_combo.setMinimumHeight(32)
        for width in (4, 2):
            self.tab_width_combo.addItem(
                I18n.tr("toolbox.clean.tab_width_value", width=width), width
            )
        self.tab_width_combo.setMaximumWidth(140)
        tab_row.addWidget(self.tab_width_combo)
        tab_row.addStretch()
        options.body.addLayout(tab_row)

        hint = QLabel(I18n.tr("toolbox.clean.hint"))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        options.body.addWidget(hint)
        root.addWidget(options)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.status_label = QLabel()
        self.status_label.setObjectName("Muted")
        actions.addWidget(self.status_label, 1)
        self.preview_btn = QPushButton(I18n.tr("toolbox.clean.preview"))
        self.preview_btn.setMinimumHeight(32)
        self.preview_btn.clicked.connect(self._preview)
        actions.addWidget(self.preview_btn)
        self.apply_btn = QPushButton(I18n.tr("toolbox.clean.apply"))
        self.apply_btn.setMinimumHeight(32)
        self.apply_btn.setProperty("role", "primary")
        self.apply_btn.clicked.connect(self._apply)
        actions.addWidget(self.apply_btn)
        root.addLayout(actions)

        self.result_edit = QPlainTextEdit()
        self.result_edit.setReadOnly(True)
        self.result_edit.setPlaceholderText(I18n.tr("toolbox.clean.result_placeholder"))
        self.result_edit.setMinimumHeight(160)
        self.result_edit.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        root.addWidget(self.result_edit, 1)

        self._on_mode_changed()

    def _browse_folder(self):
        start = self.folder_edit.text().strip() or os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(
            self, I18n.tr("toolbox.clean.select_folder_title"), start
        )
        if folder:
            self.folder_edit.setText(os.path.normpath(folder))

    def _on_mode_changed(self, _index: int = 0):
        mode = self.mode_combo.currentData()
        self.pattern_edit.setEnabled(mode != "all")
        self.pattern_edit.setPlaceholderText(
            I18n.tr(f"toolbox.clean.pattern.{mode}_placeholder")
        )

    def _on_replace_toggled(self, checked: bool):
        self.tab_width_combo.setEnabled(checked)

    def _on_folder_text_changed(self, _text: str):
        if self._excluded:
            self._excluded.clear()
        self._update_excluded_label()

    def _update_excluded_label(self):
        if self._excluded:
            self.exclude_label.setText(
                I18n.tr("toolbox.clean.excluded_count", count=len(self._excluded))
            )
        else:
            self.exclude_label.setText(I18n.tr("toolbox.clean.excluded_none"))

    def _target_options(self):
        folder = self.folder_edit.text().strip()
        if not folder or not os.path.isdir(folder):
            self._warn(I18n.tr("toolbox.clean.folder_required"))
            return None
        mode = self.mode_combo.currentData()
        pattern = self.pattern_edit.text()
        if mode != "all":
            if not pattern.strip():
                self._warn(I18n.tr("toolbox.clean.pattern_required"))
                return None
            try:
                toolbox_ops.validate_pattern(mode, pattern)
            except re.error as exc:
                self._warn(I18n.tr("toolbox.clean.invalid_regex", error=str(exc)))
                return None
            except ValueError:
                self._warn(I18n.tr("toolbox.clean.pattern_required"))
                return None
        return {
            "root": folder,
            "mode": mode,
            "pattern": pattern,
            "recursive": self.recursive_chk.isChecked(),
        }

    def _collect_options(self):
        target = self._target_options()
        if target is None:
            return None
        strip_trailing = self.strip_chk.isChecked()
        replace_tabs = self.replace_chk.isChecked()
        if not strip_trailing and not replace_tabs:
            self._warn(I18n.tr("toolbox.clean.option_required"))
            return None
        return {
            **target,
            "strip_trailing": strip_trailing,
            "replace_tabs": replace_tabs,
            "tab_width": self.tab_width_combo.currentData(),
            "excluded": sorted(self._excluded),
        }

    def _choose_exclusions(self):
        target = self._target_options()
        if target is None:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            candidates = toolbox_ops.collect_files(
                target["root"], target["mode"], target["pattern"],
                target["recursive"],
            )
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._warn(str(exc))
            return
        QApplication.restoreOverrideCursor()
        if not candidates:
            QMessageBox.information(
                self,
                I18n.tr("toolbox.clean.exclude_title"),
                I18n.tr("toolbox.clean.no_match"),
            )
            return
        dialog = _ExcludeDialog(target["root"], candidates, self._excluded, self)
        if dialog.exec() != QDialog.Accepted:
            return
        self._excluded = set(dialog.excluded_paths())
        self._update_excluded_label()

    def _preview(self):
        options = self._collect_options()
        if options is None:
            return
        self.result_edit.clear()
        self._start(options, write=False, phase="preview")

    def _apply(self):
        options = self._collect_options()
        if options is None:
            return
        self.result_edit.clear()
        self._pending = options
        self._start(options, write=False, phase="confirm")

    def _start(self, options: dict, write: bool, phase: str):
        self._phase = phase
        self._set_busy(True)
        self.status_label.setText(I18n.tr(
            "toolbox.clean.running" if write else "toolbox.clean.scanning"
        ))
        worker = _CleanWorker(write=write, **options)
        self._worker = worker
        worker.progress.connect(self._on_progress)
        worker.done.connect(self._on_done)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_progress(self, done: int, total: int):
        if self._phase == "apply":
            text = I18n.tr("toolbox.clean.running_progress", done=done, total=total)
        else:
            text = I18n.tr("toolbox.clean.scanning_progress", done=done, total=total)
        self.status_label.setText(text)

    def _on_done(self, payload: dict):
        root = payload["root"]
        results = payload["results"]
        if self._phase == "confirm":
            changed = sum(1 for item in results if item["status"] == "changed")
            if changed == 0:
                self._phase = ""
                self._render_results(root, results, applied=False)
                return
            reply = QMessageBox.question(
                self,
                I18n.tr("toolbox.clean.confirm_title"),
                I18n.tr("toolbox.clean.confirm", count=changed),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                self._phase = ""
                self._pending = None
                self._render_results(root, results, applied=False)
                return
            options = self._pending
            self._pending = None
            self._start(options, write=True, phase="apply")
            return
        applied = self._phase == "apply"
        self._phase = ""
        self._pending = None
        self._render_results(root, results, applied=applied)

    def _on_failed(self, message: str):
        self._phase = ""
        self._pending = None
        self.status_label.setText("")
        self._warn(message)

    def _on_finished(self):
        if self.sender() is self._worker:
            self._worker = None
            self._set_busy(False)

    def _render_results(self, root: str, results: list, applied: bool):
        changed = [r for r in results if r["status"] == "changed"]
        unchanged = sum(1 for r in results if r["status"] == "unchanged")
        skipped = [r for r in results if r["status"] == "skipped"]
        errors = [r for r in results if r["status"] == "error"]

        summary = I18n.tr(
            "toolbox.clean.apply_summary" if applied else "toolbox.clean.preview_summary",
            matched=len(results), changed=len(changed), unchanged=unchanged,
            skipped=len(skipped), errors=len(errors),
        )
        lines = [summary]
        if not results:
            lines.append(I18n.tr("toolbox.clean.no_match"))
        item_key = (
            "toolbox.clean.item.applied" if applied else "toolbox.clean.item.changed"
        )
        for item in changed:
            rel = os.path.relpath(item["path"], root)
            lines.append(I18n.tr(
                item_key, path=rel,
                trailing=item["trailing"], tabs=item["tabs"],
            ))
        for item in skipped:
            rel = os.path.relpath(item["path"], root)
            reason = I18n.tr(f"toolbox.clean.reason.{item.get('reason') or 'binary'}")
            lines.append(I18n.tr("toolbox.clean.item.skipped", path=rel, reason=reason))
        for item in errors:
            rel = os.path.relpath(item["path"], root)
            lines.append(I18n.tr(
                "toolbox.clean.item.error", path=rel, error=item.get("error", "")
            ))
        self.result_edit.setPlainText("\n".join(lines))
        self.status_label.setText(summary)
        if applied and changed:
            show_toast(
                self,
                I18n.tr("toolbox.clean.applied_toast", count=len(changed)),
                "danger" if errors else "success",
            )

    def _set_busy(self, busy: bool):
        for widget in (
            self.folder_edit, self.browse_btn, self.mode_combo,
            self.pattern_edit, self.recursive_chk, self.exclude_btn,
            self.strip_chk, self.replace_chk, self.tab_width_combo,
            self.preview_btn, self.apply_btn,
        ):
            widget.setEnabled(not busy)
        if not busy:
            self.tab_width_combo.setEnabled(self.replace_chk.isChecked())
            self.pattern_edit.setEnabled(self.mode_combo.currentData() != "all")

    def _warn(self, message: str):
        QMessageBox.warning(self, I18n.tr("error.title"), message)


class _HashTab(QWidget):
    """文件 Hash：选择多个文件，按所选算法计算摘要。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._files = []
        self._worker = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 16, 0, 0)
        root.setSpacing(16)

        card = Card(I18n.tr("toolbox.hash.files_title"))
        card.body.setSpacing(10)

        algo_row = QHBoxLayout()
        algo_row.setSpacing(8)
        algo_row.addWidget(QLabel(I18n.tr("toolbox.hash.algorithm")))
        self.algo_combo = QComboBox()
        self.algo_combo.setMinimumHeight(32)
        for name, label in _HASH_ALGORITHMS:
            self.algo_combo.addItem(label, name)
        self.algo_combo.setCurrentIndex(max(0, self.algo_combo.findData("sha256")))
        self.algo_combo.setMaximumWidth(180)
        algo_row.addWidget(self.algo_combo)
        algo_row.addStretch()
        card.body.addLayout(algo_row)

        self.files_list = QListWidget()
        self.files_list.setMinimumHeight(120)
        self.files_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        card.body.addWidget(self.files_list)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.add_btn = QPushButton(I18n.tr("toolbox.hash.add_files"))
        self.add_btn.setMinimumHeight(32)
        self.add_btn.clicked.connect(self._add_files)
        self.remove_btn = QPushButton(I18n.tr("toolbox.hash.remove_selected"))
        self.remove_btn.setMinimumHeight(32)
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton(I18n.tr("toolbox.hash.clear"))
        self.clear_btn.setMinimumHeight(32)
        self.clear_btn.clicked.connect(self._clear_files)
        buttons.addWidget(self.add_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addWidget(self.clear_btn)
        buttons.addStretch()
        card.body.addLayout(buttons)
        root.addWidget(card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.status_label = QLabel(I18n.tr("toolbox.hash.files_empty"))
        self.status_label.setObjectName("Muted")
        actions.addWidget(self.status_label, 1)
        self.copy_btn = QPushButton(I18n.tr("toolbox.hash.copy"))
        self.copy_btn.setMinimumHeight(32)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_results)
        actions.addWidget(self.copy_btn)
        self.compute_btn = QPushButton(I18n.tr("toolbox.hash.compute"))
        self.compute_btn.setMinimumHeight(32)
        self.compute_btn.setProperty("role", "primary")
        self.compute_btn.clicked.connect(self._compute)
        actions.addWidget(self.compute_btn)
        root.addLayout(actions)

        self.table = QTableWidget(0, 4)
        self.table.setMinimumHeight(180)
        self.table.setHorizontalHeaderLabels([
            I18n.tr("toolbox.hash.col.file"),
            I18n.tr("toolbox.hash.col.size"),
            I18n.tr("toolbox.hash.col.algorithm"),
            I18n.tr("toolbox.hash.col.hash"),
        ])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

    def _refresh_list(self):
        self.files_list.clear()
        for path in self._files:
            item = QListWidgetItem(path)
            item.setToolTip(path)
            self.files_list.addItem(item)
        if self._files:
            self.status_label.setText(
                I18n.tr("toolbox.hash.selected_count", count=len(self._files))
            )
        else:
            self.status_label.setText(I18n.tr("toolbox.hash.files_empty"))

    def _add_files(self):
        paths, _filter = QFileDialog.getOpenFileNames(
            self,
            I18n.tr("toolbox.hash.select_files_title"),
            "",
            I18n.tr("toolbox.hash.file_filter"),
        )
        if not paths:
            return
        existing = set(self._files)
        for path in paths:
            full = os.path.abspath(path)
            if full not in existing:
                existing.add(full)
                self._files.append(full)
        self._refresh_list()

    def _remove_selected(self):
        rows = sorted(
            (self.files_list.row(item) for item in self.files_list.selectedItems()),
            reverse=True,
        )
        for row in rows:
            if 0 <= row < len(self._files):
                self._files.pop(row)
        self._refresh_list()

    def _clear_files(self):
        self._files.clear()
        self.table.setRowCount(0)
        self.copy_btn.setEnabled(False)
        self._refresh_list()

    def _compute(self):
        if self._worker is not None:
            return
        if not self._files:
            self._warn(I18n.tr("toolbox.hash.need_files"))
            return
        algorithm = self.algo_combo.currentData()
        self.table.setRowCount(0)
        self._set_busy(True)
        self.status_label.setText(
            I18n.tr("toolbox.hash.running", done=0, total=len(self._files))
        )
        worker = _HashWorker(list(self._files), algorithm)
        self._worker = worker
        worker.progress.connect(self._on_progress)
        worker.done.connect(self._on_done)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_progress(self, done: int, total: int):
        self.status_label.setText(
            I18n.tr("toolbox.hash.running", done=done, total=total)
        )

    def _on_done(self, payload: dict):
        algorithm = payload["algorithm"]
        results = payload["results"]
        label = _ALGO_LABELS.get(algorithm, algorithm.upper())
        self.table.setRowCount(len(results))
        for row, item in enumerate(results):
            error = item.get("error", "")
            path_item = QTableWidgetItem(item["path"])
            path_item.setToolTip(item["path"])
            size_item = QTableWidgetItem("-" if error else _format_size(item["size"]))
            algo_item = QTableWidgetItem(label)
            if error:
                hash_item = QTableWidgetItem(
                    I18n.tr("toolbox.hash.failed_cell", error=error)
                )
            else:
                hash_item = QTableWidgetItem(item["hash"])
            hash_item.setToolTip(hash_item.text())
            for col, cell in enumerate((path_item, size_item, algo_item, hash_item)):
                self.table.setItem(row, col, cell)
        ok_count = sum(1 for item in results if not item.get("error"))
        summary = I18n.tr(
            "toolbox.hash.done", count=ok_count, algorithm=label
        )
        self.status_label.setText(summary)
        self.copy_btn.setEnabled(self.table.rowCount() > 0)
        show_toast(self, summary, "success" if ok_count == len(results) else "danger")

    def _on_failed(self, message: str):
        self.status_label.setText("")
        self._warn(I18n.tr("toolbox.hash.failed", error=message))

    def _on_finished(self):
        if self.sender() is self._worker:
            self._worker = None
            self._set_busy(False)

    def _copy_results(self):
        if self.table.rowCount() == 0:
            return
        lines = []
        for row in range(self.table.rowCount()):
            cells = []
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col)
                cells.append(item.text() if item is not None else "")
            lines.append("\t".join(cells))
        QApplication.clipboard().setText("\n".join(lines))
        self.status_label.setText(I18n.tr("toolbox.hash.copied"))
        show_toast(self, I18n.tr("toolbox.hash.copied"))

    def _set_busy(self, busy: bool):
        for widget in (
            self.algo_combo, self.add_btn, self.remove_btn, self.clear_btn,
            self.compute_btn, self.files_list,
        ):
            widget.setEnabled(not busy)
        self.copy_btn.setEnabled(not busy and self.table.rowCount() > 0)

    def _warn(self, message: str):
        QMessageBox.warning(self, I18n.tr("error.title"), message)


class ToolboxPage(QScrollArea):
    """工具箱：顶部切换代码清理 / 文件 Hash。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(16)

        root.addWidget(PageHeader(
            I18n.tr("toolbox.page.title"), I18n.tr("toolbox.page.subtitle")
        ))

        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(8)
        self._clean_btn = QPushButton(I18n.tr("toolbox.tab.clean"))
        self._clean_btn.setMinimumHeight(32)
        self._clean_btn.setProperty("role", "segment")
        self._clean_btn.setCheckable(True)
        self._hash_btn = QPushButton(I18n.tr("toolbox.tab.hash"))
        self._hash_btn.setMinimumHeight(32)
        self._hash_btn.setProperty("role", "segment")
        self._hash_btn.setCheckable(True)
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self._clean_btn)
        group.addButton(self._hash_btn)
        self._clean_btn.clicked.connect(lambda: self._switch(0))
        self._hash_btn.clicked.connect(lambda: self._switch(1))
        tabs_row.addWidget(self._clean_btn)
        tabs_row.addWidget(self._hash_btn)
        tabs_row.addStretch()
        root.addLayout(tabs_row)

        self._stack = QStackedWidget()
        self._clean_tab = _CleanTab()
        self._hash_tab = _HashTab()
        self._stack.addWidget(self._clean_tab)
        self._stack.addWidget(self._hash_tab)
        root.addWidget(self._stack, 1)

        self._clean_btn.setChecked(True)
        self.setWidget(content)

    def _switch(self, index: int):
        self._stack.setCurrentIndex(index)
        if index == 0:
            self._clean_btn.setChecked(True)
        else:
            self._hash_btn.setChecked(True)
