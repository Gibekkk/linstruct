"""Colour themes: Catppuccin (Frappé by default; Macchiato, Mocha, Latte) and Linstruct's
original dark theme.  Every theme is one palette of named colours; the Qt palette, the style
sheet, the event sheet and the layout view all take their colours from it, so switching theme
(Preferences) recolours everything at once.

Catppuccin colours: https://github.com/catppuccin/palette (MIT)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

_CATPPUCCIN = {
    "frappe": dict(
        rosewater="#f2d5cf", flamingo="#eebebe", pink="#f4b8e4", mauve="#ca9ee6", red="#e78284",
        maroon="#ea999c", peach="#ef9f76", yellow="#e5c890", green="#a6d189", teal="#81c8be",
        sky="#99d1db", sapphire="#85c1dc", blue="#8caaee", lavender="#babbf1", text="#c6d0f5",
        subtext1="#b5bfe2", subtext0="#a5adce", overlay2="#949cbb", overlay1="#838ba7",
        overlay0="#737994", surface2="#626880", surface1="#51576d", surface0="#414559",
        base="#303446", mantle="#292c3c", crust="#232634"),
    "macchiato": dict(
        rosewater="#f4dbd6", flamingo="#f0c6c6", pink="#f5bde6", mauve="#c6a0f6", red="#ed8796",
        maroon="#ee99a0", peach="#f5a97f", yellow="#eed49f", green="#a6da95", teal="#8bd5ca",
        sky="#91d7e3", sapphire="#7dc4e4", blue="#8aadf4", lavender="#b7bdf8", text="#cad3f5",
        subtext1="#b8c0e0", subtext0="#a5adcb", overlay2="#939ab7", overlay1="#8087a2",
        overlay0="#6e738d", surface2="#5b6078", surface1="#494d64", surface0="#363a4f",
        base="#24273a", mantle="#1e2030", crust="#181926"),
    "mocha": dict(
        rosewater="#f5e0dc", flamingo="#f2cdcd", pink="#f5c2e7", mauve="#cba6f7", red="#f38ba8",
        maroon="#eba0ac", peach="#fab387", yellow="#f9e2af", green="#a6e3a1", teal="#94e2d5",
        sky="#89dceb", sapphire="#74c7ec", blue="#89b4fa", lavender="#b4befe", text="#cdd6f4",
        subtext1="#bac2de", subtext0="#a6adc8", overlay2="#9399b2", overlay1="#7f849c",
        overlay0="#6c7086", surface2="#585b70", surface1="#45475a", surface0="#313244",
        base="#1e1e2e", mantle="#181825", crust="#11111b"),
    "latte": dict(
        rosewater="#dc8a78", flamingo="#dd7878", pink="#ea76cb", mauve="#8839ef", red="#d20f39",
        maroon="#e64553", peach="#fe640b", yellow="#df8e1d", green="#40a02b", teal="#179299",
        sky="#04a5e5", sapphire="#209fb5", blue="#1e66f5", lavender="#7287fd", text="#4c4f69",
        subtext1="#5c5f77", subtext0="#6c6f85", overlay2="#7c7f93", overlay1="#8c8fa1",
        overlay0="#9ca0b0", surface2="#acb0be", surface1="#bcc0cc", surface0="#ccd0da",
        base="#eff1f5", mantle="#e6e9ef", crust="#dce0e8"),
}

# Linstruct's original dark theme, in the same names
_CLASSIC = dict(
    rosewater="#f2d5cf", flamingo="#eebebe", pink="#f4b8e4", mauve="#c792ea", red="#e06c6c",
    maroon="#d05050", peach="#e7b878", yellow="#f1e6b2", green="#5cc85c", teal="#4fb6a8",
    sky="#72aee8", sapphire="#4f7aa8", blue="#72aee8", lavender="#9fb4e8", text="#e3e6ea",
    subtext1="#c4c9cf", subtext0="#aab4c2", overlay2="#9aa0a6", overlay1="#8a9097",
    overlay0="#73787e", surface2="#4a4f55", surface1="#3e4248", surface0="#34383d",
    base="#2b2e32", mantle="#1f2124", crust="#1b1d20")

THEMES = {
    "catppuccin-frappe": ("Catppuccin Frappé (soft dark)", _CATPPUCCIN["frappe"], True),
    "catppuccin-macchiato": ("Catppuccin Macchiato (dark)", _CATPPUCCIN["macchiato"], True),
    "catppuccin-mocha": ("Catppuccin Mocha (darkest)", _CATPPUCCIN["mocha"], True),
    "catppuccin-latte": ("Catppuccin Latte (light)", _CATPPUCCIN["latte"], False),
    "classic-dark": ("Linstruct classic dark", _CLASSIC, True),
}
DEFAULT = "catppuccin-frappe"

# the colours of the current theme (filled by apply_theme): the palette names plus derived ones
P: dict[str, str] = {}
current_name = ""


class _Notifier(QObject):
    changed = Signal(str)


notifier = _Notifier()      # notifier.changed(name) after the theme changes


def mix(a: str, b: str, t: float) -> str:
    """a blended into b: t = 1 gives a, 0 gives b."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() * t + cb.red() * (1 - t)), round(ca.green() * t + cb.green() * (1 - t)),
                  round(ca.blue() * t + cb.blue() * (1 - t))).name()


def labels() -> list[tuple[str, str]]:
    return [(k, v[0]) for k, v in THEMES.items()]


def saved_name() -> str:
    """The theme to use: $LINSTRUCT_THEME (set by the Nix module) if valid, else Preferences."""
    import os
    env = os.environ.get("LINSTRUCT_THEME", "").strip()
    if env in THEMES:
        return env
    name = QSettings("Linstruct", "Linstruct").value("theme", DEFAULT)
    return name if name in THEMES else DEFAULT


def theme_locked() -> bool:
    import os
    return os.environ.get("LINSTRUCT_THEME", "").strip() in THEMES


def _derive(c: dict, dark: bool) -> dict:
    p = dict(c)
    p["dark"] = "1" if dark else ""
    p["accent"] = p["blue"]
    p["sel"] = mix(c["blue"], c["base"], 0.40 if dark else 0.28)          # selection backgrounds
    p["sel_strong"] = mix(c["blue"], c["base"], 0.58 if dark else 0.40)
    p["layout_outside"] = c["crust"] if dark else c["surface1"]           # around the layout
    p["window_rect"] = c["overlay0"]
    return p


def event_colors() -> dict:
    """Colours for the painted event sheet (keys used by event_view.C)."""
    c, dark = P, bool(P.get("dark"))
    return {
        "bg": c["crust"] if dark else c["mantle"], "cond": c["surface0"], "act": c["base"],
        "border": c["surface1"], "num_bg": c["mantle"] if dark else c["crust"], "num_fg": c["overlay1"],
        "text": c["text"], "dim": c["overlay1"], "sel": c["sel"], "sel_row": c["sel_strong"],
        "hover": c["surface1"] if dark else c["surface0"],
        "group": mix(c["blue"], c["base"], 0.28 if dark else 0.22), "group_off": c["surface1"],
        "group_fg": c["text"],
        "comment": mix(c["yellow"], c["base"], 0.22 if dark else 0.30), "comment_fg": c["text"],
        "comment_border": mix(c["yellow"], c["base"], 0.45),
        "var": mix(c["sapphire"], c["base"], 0.14), "link": c["blue"], "str": c["peach"],
        "drop": c["peach"], "strip": c["surface1"], "or": c["mauve"], "red": c["red"],
        "desc": c["subtext0"], "icon_backdrop": c["surface2"] if dark else c["surface0"], "toggle": c["overlay2"],
    }


def _stylesheet() -> str:
    c = P
    check = (Path(__file__).resolve().parent.parent / "resources" / "check.svg").as_posix()
    return f"""
QToolTip {{ color: {c['text']}; background: {c['surface0']}; border: 1px solid {c['surface2']}; }}
QTreeView::item, QListView::item {{ padding: 2px 1px; }}
QCheckBox::indicator, QTreeView::indicator, QListView::indicator {{
    width: 13px; height: 13px; border: 1px solid {c['overlay1']}; border-radius: 3px; background: {c['mantle']}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked {{
    background: {c['sel_strong']}; border-color: {c['blue']}; image: url({check}); }}
QCheckBox::indicator:disabled, QTreeView::indicator:disabled, QListView::indicator:disabled {{
    border-color: {c['surface2']}; }}
QHeaderView::section {{ padding: 3px 6px; background: {c['surface0']}; color: {c['subtext1']};
    border: none; border-right: 1px solid {c['surface1']}; border-bottom: 1px solid {c['surface1']}; }}
QDockWidget::title {{ background: {c['surface0']}; padding: 4px 6px; }}
QTabBar::tab:selected {{ color: {c['text']}; }}
QStatusBar {{ background: {c['mantle']}; color: {c['subtext0']}; }}
QMenu::separator {{ height: 1px; background: {c['surface1']}; margin: 3px 6px; }}
"""


def file_button_style() -> str:
    c = P
    return (f"QToolButton {{ background: {c['sel_strong']}; color: {c['text']}; font-weight: bold;"
            f" padding: 3px 10px; border: none; border-radius: 2px; }}"
            f" QToolButton:hover {{ background: {mix(c['blue'], c['base'], 0.72)}; }}"
            " QToolButton::menu-indicator { image: none; }")


def apply_theme(app: QApplication, name: str | None = None) -> str:
    """Apply a theme (default: the saved one). -> the name applied."""
    global current_name
    name = name if name in THEMES else saved_name()
    _label, colours, dark = THEMES[name]
    P.clear()
    P.update(_derive(colours, dark))
    current_name = name
    c = P
    app.setStyle("Fusion")
    pal = QPalette()
    roles = {
        QPalette.Window: c["base"], QPalette.WindowText: c["text"], QPalette.Base: c["mantle"],
        QPalette.AlternateBase: mix(c["mantle"], c["surface0"], 0.5), QPalette.ToolTipBase: c["surface0"],
        QPalette.ToolTipText: c["text"], QPalette.PlaceholderText: c["overlay1"], QPalette.Text: c["text"],
        QPalette.Button: c["surface0"], QPalette.ButtonText: c["text"], QPalette.BrightText: c["red"],
        QPalette.Link: c["blue"], QPalette.LinkVisited: c["mauve"], QPalette.Highlight: c["sel_strong"],
        QPalette.HighlightedText: c["text"], QPalette.Light: c["surface2"], QPalette.Midlight: c["surface1"],
        QPalette.Mid: c["surface0"] if dark else c["surface1"], QPalette.Dark: c["crust"] if dark else c["surface2"],
        QPalette.Shadow: c["crust"] if dark else c["overlay0"],
    }
    for role, col in roles.items():
        pal.setColor(role, QColor(col))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(c["overlay0"]))
    pal.setColor(QPalette.Disabled, QPalette.Highlight, QColor(c["surface1"]))
    app.setPalette(pal)
    app.setStyleSheet(_stylesheet())
    from . import event_view
    event_view.C.update(event_colors())
    notifier.changed.emit(name)
    return name


def apply_dark(app: QApplication) -> None:
    """Older name, kept for scripts: apply the saved (or default) theme."""
    apply_theme(app)
