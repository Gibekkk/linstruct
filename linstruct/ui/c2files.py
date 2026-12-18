"""Import Construct 2's files into Linstruct (File ▸ Import Construct 2 files…)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout)

from .. import c2import

EXPLAIN = ("Linstruct uses Construct 2's own runtime, plugins, templates and effects for icons, "
           "conditions and actions, preview and export. They belong to Scirra, so Linstruct can't "
           "include them; instead it copies them once from your Construct 2 (a folder, or a .zip of one) "
           "into its own data folder:<br><code>{dest}</code><br>"
           "After that the original folder (and Wine / Bottles) is no longer needed. "
           "The copy stays on this computer.")


class ImportDialog(QDialog):
    def __init__(self, parent, suggested: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Import Construct 2 files")
        self.setMinimumWidth(600)
        self.meta: dict | None = None
        v = QVBoxLayout(self)
        lab = QLabel(EXPLAIN.format(dest=c2import.data_dir()))
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.RichText)
        v.addWidget(lab)
        row = QHBoxLayout()
        self.src = QLineEdit(suggested)
        self.src.setPlaceholderText("Construct 2 folder (contains exporters/) or a .zip of it")
        row.addWidget(self.src, 1)
        b1, b2 = QPushButton("Folder…"), QPushButton(".zip…")
        b1.clicked.connect(self._pick_folder)
        b2.clicked.connect(self._pick_zip)
        row.addWidget(b1)
        row.addWidget(b2)
        v.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Import")
        bb.accepted.connect(self._import)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Construct 2 folder", self.src.text() or str(Path.home()))
        if d:
            self.src.setText(d)

    def _pick_zip(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Construct 2 .zip", str(Path.home()), "Zip archives (*.zip)")
        if f:
            self.src.setText(f)

    def _import(self) -> None:
        src = self.src.text().strip()
        if not src:
            return
        self.meta = run_import(self, src)
        if self.meta is not None:
            self.accept()


def run_import(parent, src: str) -> dict | None:
    """Import with a progress dialog; errors are shown.  -> the import info, or None."""
    prog = QProgressDialog("Copying Construct 2 files…", None, 0, 100, parent)
    prog.setWindowTitle("Import Construct 2 files")
    prog.setWindowModality(Qt.WindowModal)
    prog.setMinimumDuration(300)

    def step(done: int, total: int) -> None:
        prog.setMaximum(max(total, 1))
        prog.setValue(done)
        QApplication.processEvents()
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        return c2import.import_from(src, progress=step)
    except Exception as e:          # noqa: BLE001 — shown to the user
        QApplication.restoreOverrideCursor()
        QMessageBox.warning(parent, "Import Construct 2 files", str(e))
        return None
    finally:
        if QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()
        prog.close()


def status_text() -> str:
    d = c2import.imported_dir()
    if d is None:
        return "No imported copy."
    i = c2import.info(d)
    return (f"Imported {i.get('imported', '?')} from {i.get('source', '?')} "
            f"({i.get('files', '?')} files, {int(i.get('bytes', 0)) // (1024 * 1024)} MB).")
