"""Small icons for objects, families, System and behaviors (cached per project)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap

_cache: dict[tuple[int, str, int], QPixmap] = {}
_catalog = None   # Construct 2 plugin catalog: its PluginIcon.ico files are the real C2 icons


def set_catalog(cat) -> None:
    global _catalog
    _catalog = cat
    _cache.clear()


def addon_pixmap(kind: str, addon_id: str, size: int) -> QPixmap | None:
    """The plugin/behavior's own icon from the Construct 2 install (PluginIcon.ico)."""
    if not _catalog:
        return None
    key = (1, f"\x00{kind}:{addon_id}", size)
    if key in _cache:
        return _cache[key]
    store = _catalog.plugins if kind == "plugin" else _catalog.behaviors
    a = store.get(addon_id)
    pm = None
    if a is not None and a.settings.get("_dir"):
        from pathlib import Path
        f = Path(a.settings["_dir"]) / "PluginIcon.ico"
        if f.is_file():
            ic = QIcon(str(f))
            if not ic.isNull():
                pm = ic.pixmap(size, size)
                if pm.width() != size:
                    pm = pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _cache[key] = pm
    return pm


def _blank(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    return pm


def _letter(size: int, text: str, bg: str, fg: str = "#ffffff", round_: bool = False) -> QPixmap:
    pm = _blank(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(bg))
    r = QRectF(1, 1, size - 2, size - 2)
    if round_:
        p.drawEllipse(r)
    else:
        p.drawRoundedRect(r, size * 0.2, size * 0.2)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(6, int(size * 0.6)))
    p.setFont(f)
    p.setPen(QColor(fg))
    p.drawText(r, Qt.AlignCenter, text)
    p.end()
    return pm


def system_pixmap(size: int = 16) -> QPixmap:
    key = (0, "\x00system", size)
    if key not in _cache:
        pm = _blank(size)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(size / 2, size / 2)
        R, r = size * 0.47, size * 0.33
        path = QPainterPath()
        import math
        teeth = 8
        for i in range(teeth * 2):
            a = i * math.pi / teeth
            rad = R if i % 2 == 0 else r * 1.05
            pt = QPointF(c.x() + rad * math.cos(a), c.y() + rad * math.sin(a))
            path.lineTo(pt) if i else path.moveTo(pt)
        path.closeSubpath()
        p.setPen(QPen(QColor("#5c6b7a"), max(1.0, size / 16)))
        p.setBrush(QColor("#a9b7c6"))
        p.drawPath(path)
        p.setBrush(QColor("#3a4450"))
        p.drawEllipse(c, size * 0.14, size * 0.14)
        p.end()
        _cache[key] = pm
    return _cache[key]


def type_pixmap(c2, name: str, size: int = 16) -> QPixmap:
    """Icon for an object type, family or System. An object type shows its image (or its plugin's
    icon); a family shows its plugin's icon (a Sprite family looks like the Sprite object)."""
    if name == "System":
        return system_pixmap(size)
    key = (id(c2), name, size)
    if key in _cache:
        return _cache[key]
    pm = None
    ot = c2.object_type(name) if c2 is not None else None
    fam = None if ot is not None or c2 is None else c2.family(name)
    src = ot
    if src is not None:
        try:
            data = src.preview_image()
        except Exception:
            data = None
        if data:
            img = QImage.fromData(data)
            if not img.isNull():
                img = img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                pm = _blank(size)
                p = QPainter(pm)
                p.drawImage((size - img.width()) // 2, (size - img.height()) // 2, img)
                p.end()
    plugin = (ot.plugin if ot is not None else (fam.plugin if fam is not None else "")) or ""
    if not plugin and fam is not None and fam.members and c2.object_type(fam.members[0]) is not None:
        plugin = c2.object_type(fam.members[0]).plugin
    plugin = plugin or "?"
    if pm is None:
        ap = addon_pixmap("plugin", plugin, size)
        if ap is not None:
            pm = QPixmap(ap)
    if pm is None:
        colours = {"Text": "#4a7fc1", "Keyboard": "#6d6d6d", "Mouse": "#6d6d6d", "Touch": "#6d6d6d",
                   "Audio": "#b5651d", "Function": "#7b4fa0", "Browser": "#2f8f6f", "Sprite": "#3d8b3d"}
        pm = _letter(size, plugin[:1].upper(), colours.get(plugin, "#56606b"))
    _cache[key] = pm
    return pm


def type_icon(c2, name: str, size: int = 16) -> QIcon:
    return QIcon(type_pixmap(c2, name, size))


def behavior_pixmap(size: int = 16, behavior_id: str = "") -> QPixmap:
    if behavior_id:
        ap = addon_pixmap("behavior", behavior_id, size)
        if ap is not None:
            return ap
    key = (0, "\x00behavior", size)
    if key not in _cache:
        _cache[key] = _letter(size, "B", "#8a6d3b", round_=True)
    return _cache[key]


def glyph(kind: str, size: int = 12) -> QPixmap:
    """Condition markers: trigger (green arrow), inverted (red cross), loop."""
    key = (0, "\x00g" + kind, size)
    if key in _cache:
        return _cache[key]
    pm = _blank(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if kind == "trigger":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5cc85c"))
        path = QPainterPath()
        path.moveTo(size * 0.1, size * 0.35)
        path.lineTo(size * 0.5, size * 0.35)
        path.lineTo(size * 0.5, size * 0.1)
        path.lineTo(size * 0.95, size * 0.5)
        path.lineTo(size * 0.5, size * 0.9)
        path.lineTo(size * 0.5, size * 0.65)
        path.lineTo(size * 0.1, size * 0.65)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "inverted":
        p.setPen(QPen(QColor("#e05252"), max(1.5, size / 6), Qt.SolidLine, Qt.RoundCap))
        m = size * 0.2
        p.drawLine(QPointF(m, m), QPointF(size - m, size - m))
        p.drawLine(QPointF(size - m, m), QPointF(m, size - m))
    elif kind == "loop":
        p.setPen(QPen(QColor("#e0a040"), max(1.2, size / 8)))
        p.drawArc(QRectF(size * 0.15, size * 0.15, size * 0.7, size * 0.7), 30 * 16, 300 * 16)
    p.end()
    _cache[key] = pm
    return pm


def badge(text: str, colour: str, size: int = 16) -> QPixmap:
    key = (0, f"\x00badge{text}{colour}", size)
    if key not in _cache:
        _cache[key] = _letter(size, text, colour)
    return _cache[key]


def clear() -> None:
    _cache.clear()


def forget_project(c2) -> None:
    """Drop the cached object icons of one project (after its images or objects changed)."""
    for k in [k for k in _cache if k[0] == id(c2)]:
        del _cache[k]
