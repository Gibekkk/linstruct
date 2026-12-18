"""Preferences: theme and folders."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from . import folders, theme

NIX_NOTE = "Set by your Nix configuration."


class PreferencesDialog(QDialog):
    def __init__(self, parent, c2_install: str):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(560)
        self.s = QSettings("Linstruct", "Linstruct")
        self.old_theme = theme.current_name or theme.saved_name()
        v = QVBoxLayout(self)
        form = QFormLayout()
        v.addLayout(form)

        self.theme = QComboBox()
        for key, label in theme.labels():
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(self.old_theme)))
        self.theme.currentIndexChanged.connect(lambda _i: theme.apply_theme(QApplication.instance(),
                                                                            self.theme.currentData()))
        form.addRow("Theme:", self._with_note(self.theme, theme.theme_locked()))

        self.c2 = QLineEdit(c2_install)
        self.c2.setPlaceholderText("Folder of your Construct 2 install (contains exporters/)")
        form.addRow("Construct 2 folder:", self._with_note(self._browse_row(self.c2, "Construct 2 install folder"),
                                                           folders.c2_install_locked(), self.c2))

        # Linstruct's own copy of the Construct 2 files (File ▸ Import Construct 2 files)
        from .c2files import status_text
        self.copy_status = QLabel(status_text())
        self.copy_status.setWordWrap(True)
        imp, rem = QPushButton("Import…"), QPushButton("Remove copy")
        imp.clicked.connect(self._import)
        rem.clicked.connect(self._remove)
        cw = QWidget()
        ch = QHBoxLayout(cw)
        ch.setContentsMargins(0, 0, 0, 0)
        ch.addWidget(self.copy_status, 1)
        ch.addWidget(imp)
        ch.addWidget(rem)
        self.remove_button = rem
        rem.setEnabled(self._has_copy())
        form.addRow("Imported copy:", cw)

        self.projects = QLineEdit(folders.declared(folders.ENV_PROJECTS) or self.s.value("projects_dir", "") or "")
        self.projects.setPlaceholderText("Empty: the last folder you opened a project from")
        form.addRow("Open projects from:", self._with_note(self._browse_row(self.projects, "Projects folder"),
                                                           folders.projects_dir_locked(), self.projects))

        self.exports = QLineEdit(folders.declared(folders.ENV_EXPORTS) or self.s.value("exports_dir", "") or "")
        self.exports.setPlaceholderText("Empty: next to the project file")
        self.exports.setToolTip("Export project suggests <this folder>/<project name>-html5. A project you have "
                                "exported before keeps going to the folder you used last time.")
        form.addRow("Export projects to:", self._with_note(self._browse_row(self.exports, "Export folder"),
                                                           folders.export_dir_locked(), self.exports))

        self.err = QLabel()
        self.err.setStyleSheet(f"color: {theme.P.get('red', '#e06c6c')};")
        v.addWidget(self.err)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    @staticmethod
    def _has_copy() -> bool:
        from .. import c2import
        return c2import.imported_dir() is not None

    def _after_copy_change(self) -> None:
        from .c2files import status_text
        self.copy_status.setText(status_text())
        self.remove_button.setEnabled(self._has_copy())
        w = self.parent()
        if w is not None and hasattr(w, "ctx") and not folders.c2_install_locked():
            self.c2.setText(w.ctx.c2_install)

    def _import(self) -> None:
        w = self.parent()
        if w is not None and hasattr(w, "import_construct2"):
            w.import_construct2()
        self._after_copy_change()

    def _remove(self) -> None:
        w = self.parent()
        if w is not None and hasattr(w, "remove_imported_construct2"):
            w.remove_imported_construct2()
        self._after_copy_change()

    def _browse_row(self, edit: QLineEdit, title: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        b = QPushButton("Browse…")
        b.clicked.connect(lambda: self._browse(edit, title))
        h.addWidget(b)
        w.browse = b
        return w

    def _browse(self, edit: QLineEdit, title: str) -> None:
        d = QFileDialog.getExistingDirectory(self, title, edit.text() or str(Path.home()))
        if d:
            edit.setText(d)

    def _with_note(self, w: QWidget, locked: bool, edit: QLineEdit | None = None) -> QWidget:
        if not locked:
            return w
        w.setEnabled(False)
        box = QWidget()
        lv = QVBoxLayout(box)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(w)
        note = QLabel(NIX_NOTE)
        note.setEnabled(False)
        lv.addWidget(note)
        return box

    def _accept(self) -> None:
        c2 = self.c2.text().strip()
        if c2 and not folders.c2_install_locked() and not folders.is_c2_install(c2):
            self.err.setText("That Construct 2 folder has no exporters/html5/plugins folder.")
            return
        proj = self.projects.text().strip()
        if proj and not folders.projects_dir_locked() and not Path(proj).expanduser().is_dir():
            self.err.setText("The projects folder doesn't exist.")
            return
        exp = self.exports.text().strip()
        if exp and not folders.export_dir_locked() and not Path(exp).expanduser().is_dir():
            self.err.setText("The export folder doesn't exist.")
            return
        if not folders.export_dir_locked():
            self.s.setValue("exports_dir", str(Path(exp).expanduser()) if exp else "")
        if not theme.theme_locked():
            self.s.setValue("theme", self.theme.currentData())
        if not folders.projects_dir_locked():
            self.s.setValue("projects_dir", str(Path(proj).expanduser()) if proj else "")
        self.accept()

    def reject(self) -> None:
        if (theme.current_name or "") != self.old_theme:
            theme.apply_theme(QApplication.instance(), self.old_theme)
        super().reject()

    def c2_install(self) -> str:
        return self.c2.text().strip()
