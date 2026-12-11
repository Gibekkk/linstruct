"""Export project dialog (HTML5 website), modelled on Construct 2's export wizard."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout)


class ExportDialog(QDialog):
    def __init__(self, parent, project_path: str, has_java: bool):
        super().__init__(parent)
        self.setWindowTitle("Export project — HTML5 website")
        self.setMinimumWidth(520)
        s = QSettings("Linstruct", "Linstruct")
        v = QVBoxLayout(self)
        head = QLabel("<b>HTML5 website</b><br>Upload the exported folder to a web server, or open it with "
                      "any local web server to play.")
        head.setWordWrap(True)
        v.addWidget(head)

        row = QHBoxLayout()
        stem = Path(project_path).stem
        default = str(Path(s.value("export_dir", str(Path(project_path).parent))) / f"{stem}-html5") \
            if not s.value("export_dir") else s.value("export_dir")
        self.folder = QLineEdit(default)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(QLabel("Export to folder:"))
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        v.addLayout(row)

        box = QGroupBox("Options")
        bv = QVBoxLayout(box)
        self.minify = QCheckBox("Minify script (Closure Compiler)")
        self.obfuscate = QCheckBox("Obfuscate script (advanced optimisations: renames everything)")
        self.minify.setChecked(s.value("export_minify", "true") == "true" and has_java)
        self.obfuscate.setChecked(s.value("export_obfuscate", "true") == "true" and has_java)
        self.sheets = QCheckBox("Pack sprite frames into sprite sheets (fewer files, faster loading)")
        self.sheets.setChecked(s.value("export_spritesheets", "true") == "true")
        bv.addWidget(self.sheets)
        bv.addWidget(self.minify)
        bv.addWidget(self.obfuscate)
        if not has_java:
            for c in (self.minify, self.obfuscate):
                c.setEnabled(False)
            note = QLabel("Java was not found on this system, so the script cannot be minified or obfuscated.")
            note.setWordWrap(True)
            note.setEnabled(False)
            bv.addWidget(note)
        self.obfuscate.toggled.connect(lambda on: on and self.minify.setChecked(True))
        self.minify.toggled.connect(lambda on: on or self.obfuscate.setChecked(False))
        v.addWidget(box)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Export to folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _accept(self):
        if not self.folder.text().strip():
            return
        s = QSettings("Linstruct", "Linstruct")
        s.setValue("export_dir", self.folder.text().strip())
        s.setValue("export_spritesheets", "true" if self.sheets.isChecked() else "false")
        if self.minify.isEnabled():
            s.setValue("export_minify", "true" if self.minify.isChecked() else "false")
            s.setValue("export_obfuscate", "true" if self.obfuscate.isChecked() else "false")
        self.accept()

    def options(self) -> dict:
        return {"out_dir": self.folder.text().strip(), "minify": self.minify.isChecked(),
                "obfuscate": self.obfuscate.isChecked(), "spritesheets": self.sheets.isChecked()}
