"""Linstruct's dark theme (Fusion + a dark palette), used by default."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

DARK = {
    QPalette.Window: "#2b2e32", QPalette.WindowText: "#e3e6ea", QPalette.Base: "#1f2124",
    QPalette.AlternateBase: "#26292c", QPalette.ToolTipBase: "#31353a", QPalette.ToolTipText: "#e3e6ea",
    QPalette.PlaceholderText: "#8a9097", QPalette.Text: "#e3e6ea", QPalette.Button: "#34383d",
    QPalette.ButtonText: "#e3e6ea", QPalette.BrightText: "#ff6b6b", QPalette.Link: "#72aee8",
    QPalette.Highlight: "#2f6bb0", QPalette.HighlightedText: "#ffffff", QPalette.Light: "#4a4f55",
    QPalette.Midlight: "#3e4248", QPalette.Mid: "#2a2d31", QPalette.Dark: "#1b1d20", QPalette.Shadow: "#101113",
}

STYLE = """
QToolTip { border: 1px solid #4a4f55; }
QTreeView::item, QListView::item { padding: 2px 1px; }
QCheckBox::indicator, QTreeView::indicator, QListView::indicator {
    width: 13px; height: 13px; border: 1px solid #8a929c; border-radius: 3px; background: #1f2124; }
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked {
    background: #2f6bb0; border-color: #6aa3e0; image: url(@CHECK@); }
QCheckBox::indicator:disabled, QTreeView::indicator:disabled, QListView::indicator:disabled { border-color: #50555c; }
QHeaderView::section { padding: 3px 6px; }
QDockWidget::title { background: #34383d; padding: 4px 6px; }
QTabBar::tab:selected { color: #ffffff; }
QStatusBar { background: #24272a; }
"""


def apply_dark(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, c in DARK.items():
        pal.setColor(role, QColor(c))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#73787e"))
    pal.setColor(QPalette.Disabled, QPalette.Highlight, QColor("#3b3f44"))
    app.setPalette(pal)
    from pathlib import Path
    check = (Path(__file__).resolve().parent.parent / "resources" / "check.svg").as_posix()
    app.setStyleSheet(STYLE.replace("@CHECK@", check))
