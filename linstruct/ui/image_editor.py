"""Built-in pixel image editor for sprite frames and textures (like Construct 2's image editor):
pencil, brush, eraser, line, rectangle, ellipse, flood fill, colour picker, rectangle selection
(crop, clear, copy/paste), resize, canvas size, crop transparent edges, flip, rotate, zoom,
grid and its own undo history. "Save" hands the PNG back to the caller as one project undo step."""
from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QPainter, QPen,
                           QPixmap, QTransform)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QSpinBox,
                               QToolBar, QVBoxLayout, QWidget)

TOOLS = [("pencil", "Pencil", "P"), ("brush", "Brush", "B"), ("eraser", "Eraser", "E"), ("line", "Line", "L"),
         ("rect", "Rectangle", "R"), ("ellipse", "Ellipse", "O"), ("fill", "Fill", "F"),
         ("picker", "Colour picker", "I"), ("select", "Select", "S")]


def png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba.data())


def _tool_icon(kind: str, size: int = 20) -> QIcon:
    """Small drawn tool icons (no theme dependency)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    fg = QColor("#d8dde3")
    p.setPen(QPen(fg, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    s = size
    if kind == "pencil":
        p.drawLine(QPointF(s * .2, s * .8), QPointF(s * .78, s * .22))
        p.drawLine(QPointF(s * .2, s * .8), QPointF(s * .3, s * .62))
    elif kind == "brush":
        p.setBrush(fg)
        p.drawEllipse(QPointF(s * .35, s * .65), s * .15, s * .15)
        p.drawLine(QPointF(s * .45, s * .55), QPointF(s * .8, s * .2))
    elif kind == "eraser":
        p.setBrush(QColor("#e88"))
        p.drawRoundedRect(QRectF(s * .2, s * .35, s * .6, s * .35), 2, 2)
    elif kind == "line":
        p.drawLine(QPointF(s * .2, s * .8), QPointF(s * .8, s * .2))
    elif kind == "rect":
        p.drawRect(QRectF(s * .2, s * .25, s * .6, s * .5))
    elif kind == "ellipse":
        p.drawEllipse(QRectF(s * .18, s * .25, s * .64, s * .5))
    elif kind == "fill":
        p.setBrush(QColor("#6aa3e0"))
        p.drawPolygon([QPointF(s * .2, s * .5), QPointF(s * .5, s * .2), QPointF(s * .8, s * .5), QPointF(s * .5, s * .8)])
    elif kind == "picker":
        p.drawLine(QPointF(s * .25, s * .75), QPointF(s * .7, s * .3))
        p.setBrush(fg)
        p.drawEllipse(QPointF(s * .72, s * .28), s * .1, s * .1)
    elif kind == "select":
        p.setPen(QPen(fg, 1.4, Qt.DashLine))
        p.drawRect(QRectF(s * .2, s * .2, s * .6, s * .6))
    p.end()
    return QIcon(pm)


class Canvas(QWidget):
    changed = Signal()
    colour_picked = Signal(QColor)
    status = Signal(str)

    def __init__(self, editor: "ImageEditor"):
        super().__init__()
        self.ed = editor
        self.zoom = 8
        self.show_grid = True
        self._start: QPoint | None = None
        self._last: QPoint | None = None
        self._preview: QImage | None = None
        self.selection: QRect | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    @property
    def img(self) -> QImage:
        return self.ed.img

    def sizeHint(self) -> QSize:
        return QSize(self.img.width() * self.zoom + 2, self.img.height() * self.zoom + 2)

    def relayout(self) -> None:
        self.setFixedSize(self.sizeHint())
        self.update()

    def pixel_at(self, pos) -> QPoint:
        return QPoint(int(pos.x() // self.zoom), int(pos.y() // self.zoom))

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        w, h, z = self.img.width(), self.img.height(), self.zoom
        # checkerboard, only where it is visible
        cs = max(4, min(16, z * 2))
        vis = e.rect().intersected(QRect(0, 0, w * z, h * z))
        light, dark = QColor("#bcbcbc"), QColor("#9a9a9a")
        for y in range(vis.top() // cs * cs, vis.bottom() + 1, cs):
            for x in range(vis.left() // cs * cs, vis.right() + 1, cs):
                p.fillRect(x, y, cs, cs, dark if (x // cs + y // cs) % 2 else light)
        p.drawImage(QRect(0, 0, w * z, h * z), self._preview if self._preview is not None else self.img)
        if self.show_grid and z >= 6:
            p.setPen(QColor(0, 0, 0, 40))
            for x in range(vis.left() // z, min(w, vis.right() // z + 1) + 1):
                p.drawLine(x * z, vis.top(), x * z, vis.bottom())
            for y in range(vis.top() // z, min(h, vis.bottom() // z + 1) + 1):
                p.drawLine(vis.left(), y * z, vis.right(), y * z)
        if self.selection is not None:
            r = QRect(self.selection.x() * z, self.selection.y() * z, self.selection.width() * z, self.selection.height() * z)
            p.setPen(QPen(QColor("#ffffff"), 1, Qt.DashLine))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            p.setPen(QPen(QColor("#000000"), 1, Qt.DotLine))
            p.drawRect(r.adjusted(0, 0, -1, -1))

    # drawing helpers
    def _pen(self, painter: QPainter, erase=False) -> None:
        c = QColor(0, 0, 0, 0) if erase else self.ed.colour
        size = 1 if self.ed.tool == "pencil" else self.ed.size.value()
        painter.setPen(QPen(c, size, Qt.SolidLine, Qt.RoundCap if self.ed.tool != "pencil" else Qt.SquareCap,
                            Qt.RoundJoin))
        if erase:
            painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.setRenderHint(QPainter.Antialiasing, self.ed.antialias.isChecked() and self.ed.tool != "pencil")

    def _stroke(self, a: QPoint, b: QPoint) -> None:
        p = QPainter(self.img)
        self._pen(p, erase=self.ed.tool == "eraser")
        if self.selection is not None:
            p.setClipRect(self.selection)
        if a == b:
            if self.ed.tool == "pencil" or (self.ed.tool == "eraser" and self.ed.size.value() == 1):
                p.drawPoint(a)
            else:
                p.drawPoint(QPointF(a) + QPointF(0.5, 0.5))
        else:
            if self.ed.tool == "pencil" or self.ed.size.value() == 1:
                p.drawLine(a, b)
            else:
                p.drawLine(QPointF(a) + QPointF(.5, .5), QPointF(b) + QPointF(.5, .5))
        p.end()

    def _shape(self, target: QImage, a: QPoint, b: QPoint) -> None:
        p = QPainter(target)
        self._pen(p)
        if self.selection is not None:
            p.setClipRect(self.selection)
        r = QRect(a, b).normalized()
        if self.ed.tool == "line":
            p.drawLine(a, b)
        else:
            if self.ed.filled.isChecked():
                p.setBrush(self.ed.colour)
            if self.ed.tool == "rect":
                p.drawRect(r)
            else:
                p.drawEllipse(r)
        p.end()

    def _flood(self, at: QPoint) -> None:
        img = self.img
        w, h = img.width(), img.height()
        if not (0 <= at.x() < w and 0 <= at.y() < h):
            return
        target = img.pixel(at)
        new = self.ed.colour.rgba()
        if target == new:
            return
        clip = self.selection or QRect(0, 0, w, h)
        stack = [(at.x(), at.y())]
        seen = set()
        while stack:
            x, y = stack.pop()
            if (x, y) in seen or not clip.contains(x, y) or img.pixel(x, y) != target:
                continue
            seen.add((x, y))
            img.setPixel(x, y, new)
            stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))

    # mouse
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton and self.ed.tool != "select":
            px = self.pixel_at(e.position())
            if self.img.rect().contains(px):
                self.colour_picked.emit(self.img.pixelColor(px))
            return
        if e.button() != Qt.LeftButton:
            return
        px = self.pixel_at(e.position())
        t = self.ed.tool
        if t == "picker":
            if self.img.rect().contains(px):
                self.colour_picked.emit(self.img.pixelColor(px))
            return
        if t == "select":
            self._start = px
            self.selection = None
            self.update()
            return
        self.ed.push_undo()
        if t == "fill":
            self._flood(px)
            self.changed.emit()
            self.update()
            return
        self._start = self._last = px
        if t in ("pencil", "brush", "eraser"):
            self._stroke(px, px)
            self.update()

    def mouseMoveEvent(self, e) -> None:
        px = self.pixel_at(e.position())
        c = self.img.pixelColor(px) if self.img.rect().contains(px) else None
        self.status.emit(f"{px.x()}, {px.y()}" + (f"   rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})" if c else ""))
        if self._start is None:
            return
        t = self.ed.tool
        if t in ("pencil", "brush", "eraser"):
            self._stroke(self._last, px)
            self._last = px
        elif t in ("line", "rect", "ellipse"):
            self._preview = self.img.copy()
            self._shape(self._preview, self._start, px)
        elif t == "select":
            r = QRect(self._start, px).normalized().intersected(self.img.rect())
            self.selection = r if r.width() > 0 and r.height() > 0 else None
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self._start is None:
            return
        px = self.pixel_at(e.position())
        t = self.ed.tool
        if t in ("line", "rect", "ellipse"):
            self._preview = None
            self._shape(self.img, self._start, px)
        self._start = self._last = None
        if t != "select":
            self.changed.emit()
        self.update()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.ed.set_zoom(self.zoom + (1 if e.angleDelta().y() > 0 else -1))
            e.accept()
        else:
            super().wheelEvent(e)


class SizeDialog(QDialog):
    def __init__(self, parent, title: str, w: int, h: int, anchor=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.w = QSpinBox()
        self.h = QSpinBox()
        for sb, v in ((self.w, w), (self.h, h)):
            sb.setRange(1, 8192)
            sb.setValue(v)
        self.keep = QCheckBox("Keep aspect ratio")
        self.keep.setChecked(not anchor)
        self.ratio = w / max(1, h)
        self.w.valueChanged.connect(lambda v: self.keep.isChecked() and self._sync(self.h, round(v / self.ratio)))
        self.h.valueChanged.connect(lambda v: self.keep.isChecked() and self._sync(self.w, round(v * self.ratio)))
        f = QFormLayout(self)
        f.addRow("Width:", self.w)
        f.addRow("Height:", self.h)
        f.addRow(self.keep)
        if anchor:
            f.addRow(QLabel("The image stays centred; new space is transparent."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    @staticmethod
    def _sync(sb: QSpinBox, v: int) -> None:
        sb.blockSignals(True)
        sb.setValue(max(1, v))
        sb.blockSignals(False)


class ImageEditor(QDialog):
    """Edit one image. `on_save(png_bytes)` is called when the user saves."""

    def __init__(self, data: bytes, title: str, on_save, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Edit image: {title}")
        self.resize(980, 720)
        self.on_save = on_save
        img = QImage.fromData(data) if data else QImage()
        if img.isNull():
            img = QImage(64, 64, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
        self.img = img.convertToFormat(QImage.Format_ARGB32)
        self.undo_stack: list[QImage] = []
        self.redo_stack: list[QImage] = []
        self.dirty = False
        self.tool = "pencil"
        self.colour = QColor(0, 0, 0, 255)

        tb = QToolBar()
        tb.setIconSize(QSize(20, 20))
        tb.setOrientation(Qt.Vertical)
        group = QActionGroup(self)
        for key, text, sc in TOOLS:
            a = QAction(_tool_icon(key), f"{text} ({sc})", self)
            a.setCheckable(True)
            a.setChecked(key == self.tool)
            a.setShortcut(QKeySequence(sc))
            a.triggered.connect(lambda _on, k=key: self.set_tool(k))
            group.addAction(a)
            tb.addAction(a)

        self.canvas = Canvas(self)
        self.canvas.changed.connect(self._changed)
        self.canvas.colour_picked.connect(self.set_colour)
        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setAlignment(Qt.AlignCenter)
        scroll.setStyleSheet("QScrollArea { background: #3a3d41; }")

        # options row
        self.colour_btn = QPushButton()
        self.colour_btn.setFixedWidth(64)
        self.colour_btn.setToolTip("Drawing colour (right-click the image to pick a colour)")
        self.colour_btn.clicked.connect(self._choose_colour)
        self.size = QSpinBox()
        self.size.setRange(1, 64)
        self.size.setValue(1)
        self.size.setPrefix("Size ")
        self.filled = QCheckBox("Filled shapes")
        self.antialias = QCheckBox("Smooth")
        self.grid = QCheckBox("Grid")
        self.grid.setChecked(True)
        self.grid.toggled.connect(lambda on: (setattr(self.canvas, "show_grid", on), self.canvas.update()))
        self.zoom_lbl = QLabel()
        opts = QHBoxLayout()
        for wdg in (QLabel("Colour:"), self.colour_btn, self.size, self.filled, self.antialias, self.grid):
            opts.addWidget(wdg)
        opts.addStretch(1)
        for text, fn in (("−", lambda: self.set_zoom(self.canvas.zoom - 1)), ("+", lambda: self.set_zoom(self.canvas.zoom + 1))):
            b = QPushButton(text)
            b.setFixedWidth(28)
            b.clicked.connect(fn)
            opts.addWidget(b)
        opts.addWidget(self.zoom_lbl)

        # operations row
        ops = QHBoxLayout()
        for text, fn, tip in (
                ("Undo", self.undo, "Ctrl+Z"), ("Redo", self.redo, "Ctrl+Y"),
                ("Resize…", self.resize_image, "Scale the image"),
                ("Canvas size…", self.canvas_size, "Add or remove space around the image"),
                ("Crop", self.crop, "Crop to the selection, or to the visible pixels"),
                ("Clear", self.clear, "Clear the selection (or everything) to transparent"),
                ("Flip ↔", lambda: self.transform("h"), "Mirror"), ("Flip ↕", lambda: self.transform("v"), "Flip"),
                ("Rotate ⟳", lambda: self.transform("cw"), "Rotate 90° clockwise"),
                ("Rotate ⟲", lambda: self.transform("ccw"), "Rotate 90° anticlockwise"),
                ("Copy", self.copy, "Copy the selection (or image)"), ("Paste", self.paste, "Paste an image")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            ops.addWidget(b)
        ops.addStretch(1)
        for seq, fn in ((QKeySequence.Undo, self.undo), (QKeySequence.Redo, self.redo), (QKeySequence("Ctrl+Y"), self.redo),
                        (QKeySequence.Copy, self.copy), (QKeySequence.Paste, self.paste),
                        (QKeySequence.Delete, self.clear), (QKeySequence("Ctrl+S"), self.save)):
            a = QAction(self)
            a.setShortcut(seq)
            a.triggered.connect(fn)
            self.addAction(a)

        self.status = QLabel()
        self.canvas.status.connect(lambda t: self.status.setText(f"{self.img.width()} × {self.img.height()}   |   {t}"))
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)

        mid = QHBoxLayout()
        mid.addWidget(tb)
        mid.addWidget(scroll, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(opts)
        lay.addLayout(ops)
        lay.addLayout(mid, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(bb)
        lay.addLayout(bottom)
        self.set_colour(self.colour)
        fit = max(1, min(32, int(min(900 / max(1, self.img.width()), 560 / max(1, self.img.height())))))
        self.set_zoom(fit)
        self.status.setText(f"{self.img.width()} × {self.img.height()}")

    # state
    def set_tool(self, key: str) -> None:
        self.tool = key
        if key != "select":
            self.canvas.update()

    def set_colour(self, c: QColor) -> None:
        self.colour = QColor(c)
        pm = QPixmap(48, 16)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.fillRect(0, 0, 48, 16, QColor("#bcbcbc"))
        p.fillRect(0, 0, 8, 8, QColor("#9a9a9a"))
        p.fillRect(QRect(0, 0, 48, 16), self.colour)
        p.end()
        self.colour_btn.setIcon(QIcon(pm))
        self.colour_btn.setIconSize(QSize(48, 16))

    def _choose_colour(self) -> None:
        c = QColorDialog.getColor(self.colour, self, "Drawing colour", QColorDialog.ShowAlphaChannel)
        if c.isValid():
            self.set_colour(c)

    def set_zoom(self, z: int) -> None:
        self.canvas.zoom = max(1, min(48, z))
        self.zoom_lbl.setText(f"{self.canvas.zoom * 100}%")
        self.canvas.relayout()

    def push_undo(self) -> None:
        self.undo_stack.append(self.img.copy())
        del self.undo_stack[:-100]
        self.redo_stack.clear()

    def _changed(self) -> None:
        self.dirty = True
        self.canvas.relayout()

    def _replace(self, img: QImage) -> None:
        self.img = img.convertToFormat(QImage.Format_ARGB32)
        sel = self.canvas.selection
        if sel is not None and not self.img.rect().contains(sel):
            self.canvas.selection = None
        self._changed()

    def undo(self) -> None:
        if self.undo_stack:
            self.redo_stack.append(self.img.copy())
            self._replace(self.undo_stack.pop())

    def redo(self) -> None:
        if self.redo_stack:
            self.undo_stack.append(self.img.copy())
            self._replace(self.redo_stack.pop())

    # operations
    def resize_image(self) -> None:
        d = SizeDialog(self, "Resize image", self.img.width(), self.img.height())
        if d.exec():
            self.push_undo()
            self._replace(self.img.scaled(d.w.value(), d.h.value(), Qt.IgnoreAspectRatio,
                                          Qt.SmoothTransformation if self.antialias.isChecked() else Qt.FastTransformation))

    def canvas_size(self) -> None:
        d = SizeDialog(self, "Canvas size", self.img.width(), self.img.height(), anchor=True)
        if d.exec():
            w, h = d.w.value(), d.h.value()
            out = QImage(w, h, QImage.Format_ARGB32)
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.drawImage((w - self.img.width()) // 2, (h - self.img.height()) // 2, self.img)
            p.end()
            self.push_undo()
            self.canvas.selection = None
            self._replace(out)

    def opaque_rect(self) -> QRect:
        """Bounding box of the pixels that aren't fully transparent."""
        img = self.img.convertToFormat(QImage.Format_ARGB32)
        w, h, bpl = img.width(), img.height(), img.bytesPerLine()
        data = bytes(img.constBits())[:bpl * h]
        import sys
        a_off = 3 if sys.byteorder == "little" else 0          # ARGB32 is native-endian
        left, right, top, bottom = w, -1, None, None
        for y in range(h):
            alpha = data[y * bpl + a_off:y * bpl + w * 4:4]
            if alpha.count(0) == w:
                continue
            top = y if top is None else top
            bottom = y
            left = min(left, w - len(alpha.lstrip(b"\0")))
            right = max(right, len(alpha.rstrip(b"\0")) - 1)
        if top is None:
            return img.rect()
        return QRect(QPoint(left, top), QPoint(right, bottom))

    def crop(self) -> None:
        r = self.canvas.selection or self.opaque_rect()
        if r == self.img.rect():
            return
        self.push_undo()
        self.canvas.selection = None
        self._replace(self.img.copy(r))

    def clear(self) -> None:
        self.push_undo()
        p = QPainter(self.img)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.canvas.selection or self.img.rect(), Qt.transparent)
        p.end()
        self._changed()

    def transform(self, kind: str) -> None:
        self.push_undo()
        self.canvas.selection = None
        if kind in ("h", "v"):
            o = Qt.Orientation.Horizontal if kind == "h" else Qt.Orientation.Vertical
            if hasattr(self.img, "flipped"):        # Qt 6.9+
                self._replace(self.img.flipped(o))
            else:
                self._replace(self.img.mirrored(kind == "h", kind == "v"))
        else:
            self._replace(self.img.transformed(QTransform().rotate(90 if kind == "cw" else -90)))

    def copy(self) -> None:
        QApplication.clipboard().setImage(self.img.copy(self.canvas.selection or self.img.rect()))

    def paste(self) -> None:
        im = QApplication.clipboard().image()
        if im.isNull():
            return
        self.push_undo()
        if im.width() > self.img.width() or im.height() > self.img.height():
            if QMessageBox.question(self, "Paste", "The pasted image is bigger than this one. Enlarge the canvas?") == QMessageBox.Yes:
                out = QImage(max(im.width(), self.img.width()), max(im.height(), self.img.height()), QImage.Format_ARGB32)
                out.fill(Qt.transparent)
                p = QPainter(out)
                p.drawImage(0, 0, self.img)
                p.end()
                self.img = out
        at = self.canvas.selection.topLeft() if self.canvas.selection else QPoint(0, 0)
        p = QPainter(self.img)
        p.drawImage(at, im)
        p.end()
        self._changed()

    def save(self) -> None:
        self.on_save(png_bytes(self.img))
        self.dirty = False
        self.accept()

    def reject(self) -> None:
        if self.dirty and QMessageBox.question(self, "Edit image", "Discard your changes to this image?") != QMessageBox.Yes:
            return
        super().reject()
