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
    app.setStyleSheet(STYLE)
