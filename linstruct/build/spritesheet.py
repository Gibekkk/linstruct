"""Pack each Sprite object's animation frames into sprite sheets for export.

Fewer, larger images load faster.  The runtime finds each frame inside its sheet by the offset
and size stored in the frame entry ([file, size, x, y, w, h, ...]; w = 0 means the whole image).
Each frame gets a margin filled with copies of its edge pixels, so smoothing at the frame's border
looks exactly as with a separate image (and never picks up a neighbour), and identical frames
share one spot.  Uses Qt's image code (no window needed)."""
from __future__ import annotations

import hashlib
import re

from .compiler import Build

MAX_SIDE = 2048          # sheet size limit (fits every WebGL device)
MAX_FRAME = 1024         # bigger frames stay in their own image
PAD = 2                  # margin around each frame, filled with its edge pixels


def _qt():
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QImage, QPainter
    except ImportError:
        return None
    return QBuffer, QByteArray, QIODevice, Qt, QImage, QPainter


def _shelf_pack(sizes: list[tuple[int, int]], width: int) -> tuple[list[tuple[int, int]], int]:
    """Place frames (in the given order) on shelves of a sheet `width` wide, each with PAD around it.
    -> (frame positions, used height)."""
    pos, x, y, shelf = [], 0, 0, 0
    for w, h in sizes:
        cw, ch = w + 2 * PAD, h + 2 * PAD
        if x and x + cw > width:
            x, y, shelf = 0, y + shelf, 0
        pos.append((x + PAD, y + PAD))
        x += cw
        shelf = max(shelf, ch)
    return pos, y + shelf


def _draw_extruded(p, x: int, y: int, img) -> None:
    """Draw img at (x, y) and repeat its edge pixels PAD pixels outwards."""
    from PySide6.QtCore import QRect
    w, h = img.width(), img.height()
    p.drawImage(x, y, img)
    p.drawImage(QRect(x - PAD, y, PAD, h), img, QRect(0, 0, 1, h))
    p.drawImage(QRect(x + w, y, PAD, h), img, QRect(w - 1, 0, 1, h))
    p.drawImage(QRect(x, y - PAD, w, PAD), img, QRect(0, 0, w, 1))
    p.drawImage(QRect(x, y + h, w, PAD), img, QRect(0, h - 1, w, 1))
    for cx, cy, sx, sy in ((x - PAD, y - PAD, 0, 0), (x + w, y - PAD, w - 1, 0),
                           (x - PAD, y + h, 0, h - 1), (x + w, y + h, w - 1, h - 1)):
        p.drawImage(QRect(cx, cy, PAD, PAD), img, QRect(sx, sy, 1, 1))


def pack(proj, build: Build) -> list[str]:
    """Rewrite build's Sprite frame entries to point into new sheets (added to build.generated).
    -> warnings."""
    qt = _qt()
    if qt is None:
        return ["Sprite sheets were not made (PySide6 missing); frames are exported one by one."]
    QBuffer, QByteArray, QIODevice, Qt, QImage, QPainter = qt
    used_names = {a.out for a in build.images}
    packed_out: set[str] = set()
    for type_name, frames in build.sprite_frames.items():
        # unique images of this object type (identical frames share one spot)
        uniq: dict[str, tuple[QImage, list]] = {}
        for entry, src in frames:
            data = proj.files.get(src)
            if data is None:
                continue
            key = hashlib.sha1(data).hexdigest()
            if key not in uniq:
                img = QImage.fromData(data)
                if img.isNull() or img.width() > MAX_FRAME or img.height() > MAX_FRAME:
                    continue
                uniq[key] = (img.convertToFormat(QImage.Format_ARGB32_Premultiplied), [])
            uniq[key][1].append(entry)
        if len(uniq) < 2 and sum(len(v[1]) for v in uniq.values()) < 2:
            continue                                # one frame: nothing to gain
        items = sorted(uniq.values(), key=lambda v: (-v[0].height(), -v[0].width()))
        area = sum((i.width() + 2 * PAD) * (i.height() + 2 * PAD) for i, _ in items)
        width = min(MAX_SIDE, max(max(i.width() for i, _ in items) + 2 * PAD, int(area ** 0.5 * 1.15) + 1))
        # split into sheets that fit MAX_SIDE high
        sheets, cur = [], []
        for it in items:
            _, h = _shelf_pack([(i.width(), i.height()) for i, _ in cur + [it]], width)
            if cur and h > MAX_SIDE:
                sheets.append(cur)
                cur = []
            cur.append(it)
        if cur:
            sheets.append(cur)
        base = re.sub(r"[^a-z0-9_-]+", "", type_name.lower()) or "sprite"
        for n, sheet in enumerate(sheets):
            pos, height = _shelf_pack([(i.width(), i.height()) for i, _ in sheet], width)
            used_w = max(x + i.width() + PAD for (x, _), (i, _) in zip(pos, sheet))
            canvas = QImage(used_w, height, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(Qt.transparent)
            p = QPainter(canvas)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            for (x, y), (img, _) in zip(pos, sheet):
                _draw_extruded(p, x, y, img)
            p.end()
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            canvas.convertToFormat(QImage.Format_ARGB32).save(buf, "PNG")
            buf.close()
            png = bytes(ba.data())
            name = f"images/{base}-sheet{n}.png"
            k = 1
            while name in used_names:
                k += 1
                name = f"images/{base}-sheet{n}-{k}.png"
            used_names.add(name)
            build.generated[name] = png
            for (x, y), (img, entries) in zip(pos, sheet):
                for e in entries:
                    packed_out.add(e[0])
                    e[0], e[1], e[2], e[3], e[4], e[5] = name, len(png), x, y, img.width(), img.height()
    build.images = [a for a in build.images if a.out not in packed_out]
    return []
