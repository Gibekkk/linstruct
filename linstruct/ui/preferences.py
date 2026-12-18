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

        self.projects = QLineEdit(folders.declared(folders.ENV_PROJECTS) or self.s.value("projects_dir", "") or "")
        self.projects.setPlaceholderText("Empty: the last folder you opened a project from")
        form.addRow("Projects folder:", self._with_note(self._browse_row(self.projects, "Projects folder"),
                                                        folders.projects_dir_locked(), self.projects))

        self.err = QLabel()
        self.err.setStyleSheet(f"color: {theme.P.get('red', '#e06c6c')};")
        v.addWidget(self.err)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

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
