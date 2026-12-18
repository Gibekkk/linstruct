"""Layout editor: shows a layout's instances and lets you move/resize/add/delete them."""
from __future__ import annotations

import copy
import math
import xml.etree.ElementTree as ET

import shiboken6

from PySide6.QtCore import QEvent, QMimeData, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QImage, QPainter, QPen, QPixmap,
                           QTransform)
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QGraphicsItem, QGraphicsScene,
                               QGraphicsView, QLineEdit, QMessageBox, QPlainTextEdit, QTextEdit)

from ..model.c2 import Instance, Layout, ObjectType, fmt_num
from . import theme
from ..model.xmlio import child_text, set_child_text
from .context import Context, InsertElement, RemoveElement, SetText

OBJTYPE_MIME = "application/x-linstruct-objtype"
HANDLE = 8.0


class PixmapCache:
    def __init__(self) -> None:
        self._c: dict[str, QPixmap | None] = {}

    def clear(self) -> None:
        self._c.clear()

    def get(self, ctx: Context, rel: str | None) -> QPixmap | None:
        if not rel or ctx.proj is None:
            return None
        if rel not in self._c:
            data = ctx.proj.files.get(rel)
            pm = None
            if data:
                img = QImage.fromData(data)
                pm = QPixmap.fromImage(img) if not img.isNull() else None
            self._c[rel] = pm
        return self._c[rel]


def instance_image_rel(ctx: Context, inst: Instance) -> tuple[str | None, bool]:
    """(project file of the image to draw, tiled?)"""
    ot = ctx.c2.object_type(inst.type) if ctx.c2 else None
    if ot is None:
        return None, False
    if ot.plugin in ("TiledBg", "TiledBackground"):
        return ot.texture_path(), True
    if ot.texture_path():
        return ot.texture_path(), False
    anims = ot.animations()
    if not anims:
        return None, False
    anim = ot.animation(inst.initial_animation) or anims[0]
    p = inst.el.find("properties")
    try:
        frame = int(child_text(p, "initial-frame", "0")) if p is not None else 0
    except ValueError:
        frame = 0
    frame = max(0, min(frame, len(anim.frames) - 1)) if anim.frames else 0
    return anim.frame_path(frame), False


def parse_c2_font(spec: str) -> QFont:
    """C2 font property: 'Arial,-35,400,0' = family, height (negative: pixels,
    Windows LOGFONT style), weight (400 normal, 700 bold), italic flag."""
    font = QFont()
    parts = [p.strip() for p in spec.split(",")]
    font.setFamily(parts[0] or "Arial")
    try:
        size = float(parts[1])
        if size < 0:
            font.setPixelSize(max(1, round(-size)))
        elif size > 0:
            font.setPointSizeF(size)
    except (IndexError, ValueError):
        font.setPixelSize(16)
    try:
        font.setWeight(QFont.Weight(min(1000, max(100, int(parts[2])))))
    except (IndexError, ValueError):
        pass
    if len(parts) > 3 and parts[3] not in ("", "0"):
        font.setItalic(True)
    return font


class InstanceItem(QGraphicsItem):
    def __init__(self, view: "LayoutView", inst: Instance, z: float):
        super().__init__()
        self.view, self.inst = view, inst
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable
                      | QGraphicsItem.ItemSendsGeometryChanges)
        self.setZValue(z)
        self._resizing: str | None = None
        self._press_pos = QPointF()
        self._press_size = (0.0, 0.0)
        self.sync()

    # geometry from XML
    def sync(self) -> None:
        i = self.inst
        self.prepareGeometryChange()
        self.w = max(1.0, abs(i.world("width", 32)))
        self.h = max(1.0, abs(i.world("height", 32)))
        self.hx = i.world("hotspotX", 0.5)
        self.hy = i.world("hotspotY", 0.5)
        self.setPos(i.world("x"), i.world("y"))
        self.setRotation(math.degrees(i.world("angle")))     # stored in radians
        self.setOpacity(max(0.15, min(1.0, i.world("opacity", 1.0))))
        self.flip_x = i.world("width", 32) < 0
        self.flip_y = i.world("height", 32) < 0
        self.rel, self.tiled = instance_image_rel(self.view.ctx, i)
        props = {e.tag: (e.text or "") for e in i.properties()}
        self.text_props = props if "text" in props and self.rel is None else None
        self.setToolTip(f"{i.type} (UID {i.uid})")

    def boundingRect(self) -> QRectF:
        return QRectF(-self.hx * self.w - HANDLE, -self.hy * self.h - HANDLE,
                      self.w + 2 * HANDLE, self.h + 2 * HANDLE)

    def body(self) -> QRectF:
        return QRectF(-self.hx * self.w, -self.hy * self.h, self.w, self.h)

    def paint(self, p: QPainter, opt, widget=None) -> None:
        r = self.body()
        pm = self.view.pixmaps.get(self.view.ctx, self.rel)
        if pm is not None:
            if self.tiled:
                p.fillRect(r, QBrush(pm))
            else:
                p.save()
                if self.flip_x or self.flip_y:
                    p.translate(r.center())
                    p.scale(-1 if self.flip_x else 1, -1 if self.flip_y else 1)
                    p.translate(-r.center())
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(r, pm, QRectF(pm.rect()))
                p.restore()
        elif self.text_props is not None:
            self._paint_text(p, r)
        else:
            p.fillRect(r, QColor(120, 140, 170, 90))
            p.setPen(QPen(QColor(60, 70, 90), 0))
            p.drawRect(r)
            p.setFont(QFont("Sans", 9))
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.inst.type)
        if self.isSelected():
            pen = QPen(QColor(30, 120, 255), 0, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            p.setBrush(QColor(30, 120, 255))
            for hr in self._handles().values():
                p.drawRect(hr)

    def _paint_text(self, p: QPainter, r: QRectF) -> None:
        tp = self.text_props
        font = parse_c2_font(tp.get("font", "Arial,-16,400,0"))
        try:
            col = QColor(*[int(c) for c in tp.get("color", "0,0,0").split(",")[:3]])
        except (ValueError, TypeError):
            col = QColor(0, 0, 0)
        h = {"Left": Qt.AlignLeft, "Center": Qt.AlignHCenter, "Right": Qt.AlignRight}.get(
            tp.get("horizontal-alignment", "Left"), Qt.AlignLeft)
        v = {"Top": Qt.AlignTop, "Center": Qt.AlignVCenter, "Bottom": Qt.AlignBottom}.get(
            tp.get("vertical-alignment", "Top"), Qt.AlignTop)
        p.setFont(font)
        p.setPen(col)
        flags = h | v | (Qt.TextWordWrap if tp.get("wrapping", "Word") != "Character" else Qt.TextWrapAnywhere)
        p.drawText(r, flags, tp.get("text", ""))
        p.setPen(QPen(QColor(150, 150, 150), 0, Qt.DotLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)

    def _handles(self) -> dict[str, QRectF]:
        r = self.body()
        s = HANDLE / max(0.05, self.view.transform().m11())
        def at(x, y):
            return QRectF(x - s / 2, y - s / 2, s, s)
        return {"br": at(r.right(), r.bottom()), "r": at(r.right(), r.center().y()),
                "b": at(r.center().x(), r.bottom())}

    def mousePressEvent(self, e) -> None:
        if self.isSelected():
            for k, hr in self._handles().items():
                if hr.contains(e.pos()):
                    self._resizing = k
                    self._press_pos = e.pos()
                    self._press_size = (self.w, self.h)
                    e.accept()
                    return
        self._start = self.pos()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._resizing:
            d = e.pos() - self._press_pos
            w0, h0 = self._press_size
            self.prepareGeometryChange()
            if "r" in self._resizing:
                self.w = max(1.0, w0 + d.x())
            if "b" in self._resizing:
                self.h = max(1.0, h0 + d.y())
            if e.modifiers() & Qt.ShiftModifier and self._resizing == "br" and h0 and w0:
                k = self.w / w0
                self.h = max(1.0, h0 * k)
            self.update()
            return
        super().mouseMoveEvent(e)

    def itemChange(self, change, value):
        if (change == QGraphicsItem.ItemPositionChange and self.view.snap
                and QApplication.mouseButtons() & Qt.LeftButton and not self._resizing):
            gw, gh = self.view.grid
            return QPointF(round(value.x() / gw) * gw, round(value.y() / gh) * gh)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e) -> None:
        if self._resizing:
            self._resizing = None
            sx = -1 if self.flip_x else 1
            sy = -1 if self.flip_y else 1
            self.view.commit_world(self, {"width": self.w * sx, "height": self.h * sy}, "Resize")
            return
        super().mouseReleaseEvent(e)
        if self.pos() != getattr(self, "_start", self.pos()):
            self.view.commit_moves()


class LayoutScene(QGraphicsScene):
    def __init__(self, view: "LayoutView"):
        super().__init__()
        self.view = view

    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        lay = self.view.layout
        p.fillRect(rect, QColor(theme.P.get("layout_outside", "#a0a0a0")))
        w, h = lay.size
        layers = lay.layers()
        bg = QColor(255, 255, 255)
        for l in layers:  # bottom-most non-transparent layer colours the layout
            if not l.transparent:
                bg = QColor(*l.background)
                break
        p.fillRect(QRectF(0, 0, w, h), bg)
        ww, wh = self.view.ctx.c2.window_size
        p.setPen(QPen(QColor(theme.P.get("window_rect", "#5a5a5a")), 0, Qt.DashLine))
        p.drawRect(QRectF(0, 0, ww, wh))

    def drawForeground(self, p: QPainter, rect: QRectF) -> None:
        v = self.view
        if not v.show_grid:
            return
        gw, gh = v.grid
        scale = v.transform().m11()
        if gw * scale < 6 or gh * scale < 6:
            return   # too dense to be useful at this zoom
        w, h = v.layout.size
        r = rect.intersected(QRectF(0, 0, w, h))
        if r.isEmpty():
            return
        p.setPen(QPen(QColor(0, 0, 0, 40), 0))
        x = (int(r.left() // gw) + 1) * gw
        while x < r.right():
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            x += gw
        y = (int(r.top() // gh) + 1) * gh
        while y < r.bottom():
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            y += gh


def _typing() -> bool:
    w = QApplication.focusWidget()
    return isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)) or \
        (isinstance(w, QComboBox) and w.isEditable())


class LayoutView(QGraphicsView):
    selection_changed = Signal(object)
    mouse_moved = Signal(float, float)     # layout coordinates under the cursor
    zoom_changed = Signal(float)           # 1.0 = 100 %

    ZOOM_MIN, ZOOM_MAX = 0.05, 16.0

    def __init__(self, ctx: Context, layout: Layout):
        super().__init__()
        self.ctx, self.layout = ctx, layout
        self.pixmaps = PixmapCache()
        self.hidden_layers: set[str] = set()
        self.locked_layers: set[str] = set()
        self.current_layer: str | None = None
        self.snap, self.show_grid, self.grid = False, False, (16.0, 16.0)
        self._load_uistate()
        self.scene_ = LayoutScene(self)
        self.setScene(self.scene_)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setMouseTracking(True)          # status bar mouse position
        self.setFocusPolicy(Qt.StrongFocus)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setAcceptDrops(True)
        self._pan_from = self._right_from = None
        self._right_panned = self._space = False
        QApplication.instance().installEventFilter(self)
        self.scene_.selectionChanged.connect(self._on_sel)
        ctx.changed.connect(self._on_changed)
        self.rebuild()
        w, h = layout.size
        self.fitInView(QRectF(0, 0, w, h), Qt.KeepAspectRatio)

    def _load_uistate(self) -> None:
        """Editor-only state Construct 2 keeps next to the layout (hidden/locked
        layers, active layer, grid). Read-only: we never write uistate files."""
        rel = self.layout.rel[:-4] + ".uistate.xml" if self.layout.rel.endswith(".xml") else None
        if not rel or rel not in self.ctx.proj.files:
            return
        try:
            ui = self.ctx.proj.doc(rel)
        except Exception:
            return
        for l in ui.iter("layer"):
            if l.get("visible") == "0":
                self.hidden_layers.add(l.get("name", ""))
            if l.get("locked") == "1":
                self.locked_layers.add(l.get("name", ""))
        a = ui.find("active-layer")
        if a is not None and a.get("name"):
            self.current_layer = a.get("name")
        self.snap = child_text(ui, "snap-to-grid") == "1"
        self.show_grid = child_text(ui, "show-grid") == "1"
        try:
            self.grid = (max(1.0, float(child_text(ui, "snap-width", "16"))),
                         max(1.0, float(child_text(ui, "snap-height", "16"))))
        except ValueError:
            pass

    # ---- building ----
    def rebuild(self) -> None:
        sel = {it.inst.uid for it in self.scene_.selectedItems() if isinstance(it, InstanceItem)}
        if getattr(self, "_select_after_rebuild", None):
            sel, self._select_after_rebuild = self._select_after_rebuild, None
        self.scene_.blockSignals(True)
        self.scene_.clear()
        self.items_by_uid: dict[int, InstanceItem] = {}
        w, h = self.layout.size
        mx, my = self.layout.margins
        self.scene_.setSceneRect(QRectF(-mx, -my, w + 2 * mx, h + 2 * my))
        z = 0.0
        for layer in self.layout.layers():
            for inst in layer.instances():
                z += 1
                it = InstanceItem(self, inst, z)
                it.setVisible(layer.name not in self.hidden_layers)
                it.layer_name = layer.name
                if layer.name in self.locked_layers:
                    it.setFlag(QGraphicsItem.ItemIsSelectable, False)
                    it.setFlag(QGraphicsItem.ItemIsMovable, False)
                self.scene_.addItem(it)
                self.items_by_uid[inst.uid] = it
                if inst.uid in sel:
                    it.setSelected(True)
        self.scene_.blockSignals(False)
        if self._sel_key() != getattr(self, "_last_sel_key", None):
            self._on_sel()        # only when the selection really changed (keeps e.g. layer properties shown)

    def _sel_key(self):
        return tuple(sorted(it.inst.uid for it in self.scene_.selectedItems() if isinstance(it, InstanceItem)))

    def _on_changed(self, rel: str) -> None:
        if rel in (self.layout.rel, "") or rel.startswith(("Animations/", "Textures/")) or rel == self.ctx.proj.caproj_name:
            if rel.startswith(("Animations/", "Textures/")):
                self.pixmaps.clear()
            # rebuild after the current event: an edit is often committed from
            # inside an item's own mouse handler, and items get recreated
            if not getattr(self, "_pending", False):
                self._pending = True
                QTimer.singleShot(0, self._deferred_rebuild)

    def _deferred_rebuild(self) -> None:
        self._pending = False
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.scene_):
            return
        if self.layout.rel not in self.ctx.proj.files:
            return                # the layout was deleted; the main window closes this tab
        self.rebuild()
        self.scene_.update()

    def _on_sel(self) -> None:
        if not shiboken6.isValid(self.scene_) or not shiboken6.isValid(self):
            return   # emitted while the view is being destroyed
        items = [it for it in self.scene_.selectedItems() if isinstance(it, InstanceItem)]
        self._last_sel_key = tuple(sorted(it.inst.uid for it in items))
        self.selection_changed.emit(items[0].inst if len(items) == 1 else (self.layout if not items else [i.inst for i in items]))

    def selected_instances(self) -> list[Instance]:
        return [it.inst for it in self.scene_.selectedItems() if isinstance(it, InstanceItem)]

    # ---- committing edits as undo commands ----
    def commit_world(self, item: InstanceItem, values: dict[str, float], label: str) -> None:
        self.ctx.undo.beginMacro(label)
        w = item.inst.el.find("world")
        if w is None:
            w = ET.SubElement(item.inst.el, "world")
        for k, v in values.items():
            self.ctx.undo.push(SetText(self.ctx, self.layout.rel, w, k, fmt_num(v), label))
        self.ctx.undo.endMacro()

    def commit_moves(self) -> None:
        moved = [it for it in self.scene_.selectedItems() if isinstance(it, InstanceItem)]
        if not moved:
            return
        todo = [(it.inst.el.find("world"), it.pos().x(), it.pos().y()) for it in moved]
        self.ctx.undo.beginMacro("Move")
        for w, x, y in todo:
            if w is None:
                continue
            for k, v in (("x", x), ("y", y)):
                self.ctx.undo.push(SetText(self.ctx, self.layout.rel, w, k, fmt_num(round(v, 3)), "Move"))
        self.ctx.undo.endMacro()

    def delete_selected(self) -> None:
        sel = self.selected_instances()
        if not sel:
            return
        self.ctx.undo.beginMacro("Delete instances")
        for inst in sel:
            parent = self._parent_of(inst.el)
            if parent is not None:
                self.ctx.undo.push(RemoveElement(self.ctx, self.layout.rel, parent, inst.el))
        self.ctx.undo.endMacro()

    def duplicate_selected(self) -> None:
        sel = self.selected_instances()
        if not sel:
            return
        self.ctx.undo.beginMacro("Duplicate")
        uid = self.ctx.c2.next_uid()
        for inst in sel:
            parent = self._parent_of(inst.el)
            el = copy.deepcopy(inst.el)
            el.set("uid", str(uid))
            uid += 1
            w = el.find("world")
            if w is not None:
                set_child_text(w, "x", fmt_num(inst.world("x") + 16))
                set_child_text(w, "y", fmt_num(inst.world("y") + 16))
            self.ctx.undo.push(InsertElement(self.ctx, self.layout.rel, parent, el, label="Duplicate"))
        self.ctx.undo.endMacro()

    # ---- clipboard (instances as XML; pasting gives new UIDs) ----
    CLIP_MIME = "application/x-linstruct-instances"

    def copy(self) -> None:
        sel = self.selected_instances()
        if not sel:
            return
        root = ET.Element("instances")
        for inst in sel:
            el = copy.deepcopy(inst.el)
            root.append(el)
        md = QMimeData()
        md.setData(self.CLIP_MIME, ET.tostring(root))
        md.setText(", ".join(i.type for i in sel))
        QApplication.clipboard().setMimeData(md)

    def cut(self) -> None:
        self.copy()
        self.delete_selected()

    def paste(self) -> None:
        md = QApplication.clipboard().mimeData()
        if md is None or not md.hasFormat(self.CLIP_MIME):
            return
        try:
            root = ET.fromstring(bytes(md.data(self.CLIP_MIME)))
        except ET.ParseError:
            return
        els = [e for e in root if self.ctx.c2.object_type(e.get("type", "")) is not None]
        if not els:
            return
        # paste around the mouse if it is over the view, else offset from the originals
        vp = self.viewport().mapFromGlobal(QCursor.pos())
        at = self.mapToScene(vp) if self.viewport().rect().contains(vp) else None
        xs = [float(child_text(e.find("world"), "x", "0")) for e in els if e.find("world") is not None]
        ys = [float(child_text(e.find("world"), "y", "0")) for e in els if e.find("world") is not None]
        cx, cy = (sum(xs) / len(xs), sum(ys) / len(ys)) if xs else (0, 0)
        dx, dy = (at.x() - cx, at.y() - cy) if at is not None else (16, 16)
        layers = self.layout.layers()
        target = next((l for l in layers if l.name == self.current_layer), layers[-1] if layers else None)
        if target is None:
            return
        self.ctx.undo.beginMacro("Paste")
        uid = self.ctx.c2.next_uid()
        new = []
        for e in els:
            e.set("uid", str(uid))
            new.append(uid)
            uid += 1
            w = e.find("world")
            if w is not None:
                set_child_text(w, "x", fmt_num(round(float(child_text(w, "x", "0")) + dx, 3)))
                set_child_text(w, "y", fmt_num(round(float(child_text(w, "y", "0")) + dy, 3)))
            self.ctx.undo.push(InsertElement(self.ctx, self.layout.rel, target._instances_el(), e, label="Paste"))
        self.ctx.undo.endMacro()
        self._select_after_rebuild = set(new)

    def _parent_of(self, el: ET.Element) -> ET.Element | None:
        for p in self.layout.el.iter():
            for c in p:
                if c is el:
                    return p
        return None

    # ---- input ----
    # ---- navigation (Construct 2 style) ----
    # wheel: scroll up/down; Shift+wheel: scroll sideways; Ctrl+wheel: zoom at the
    # cursor; middle-drag or Space+drag: pan. Touchpads scroll in both directions.
    def zoom(self) -> float:
        return self.transform().m11()

    def set_zoom(self, z: float, anchor_view_pos=None) -> None:
        z = max(self.ZOOM_MIN, min(self.ZOOM_MAX, z))
        f = z / self.zoom()
        if abs(f - 1) < 1e-9:
            return
        if anchor_view_pos is not None:
            before = self.mapToScene(anchor_view_pos)
            self.setTransformationAnchor(QGraphicsView.NoAnchor)
            self.scale(f, f)
            after = self.mapToScene(anchor_view_pos)
            d = after - before
            self.translate(d.x(), d.y())
            self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        else:
            self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
            self.scale(f, f)
            self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.zoom_changed.emit(self.zoom())

    def wheelEvent(self, e) -> None:
        ad, pd = e.angleDelta(), e.pixelDelta()
        if e.modifiers() & Qt.ControlModifier:
            steps = (ad.y() or ad.x()) / 120.0
            self.set_zoom(self.zoom() * (1.2 ** steps), e.position().toPoint())
            e.accept()
            return
        dx, dy = (pd.x(), pd.y()) if not pd.isNull() else (ad.x() / 120.0 * 60, ad.y() / 120.0 * 60)
        if e.modifiers() & Qt.ShiftModifier and not dx:
            dx, dy = dy, 0
        hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
        hb.setValue(hb.value() - round(dx))
        vb.setValue(vb.value() - round(dy))
        e.accept()

    # ---- panning: right-drag, or Space + left-drag ------------------------------------------------------
    # The layout follows the mouse, like dragging a sheet of paper (drag left and the view moves
    # right).  A right click that doesn't move opens the context menu as usual.

    def _start_pan(self, pos) -> None:
        self._pan_from = pos
        self.viewport().setCursor(Qt.ClosedHandCursor)

    def _end_pan(self) -> None:
        self._pan_from = None
        self.viewport().setCursor(Qt.OpenHandCursor if self._space else Qt.ArrowCursor)

    def eventFilter(self, obj, e) -> bool:
        """Space works whenever the mouse is over the layout, even if another panel has the
        keyboard focus (but not while typing in a text field)."""
        t = e.type()
        if t == QEvent.KeyPress and e.key() == Qt.Key_Space and not e.modifiers():
            if self.isVisible() and self.viewport().underMouse() and not _typing():
                if not e.isAutoRepeat() and not self._space:
                    self._space = True
                    if self._pan_from is None:
                        self.viewport().setCursor(Qt.OpenHandCursor)
                return True
        elif t == QEvent.KeyRelease and e.key() == Qt.Key_Space and self._space:
            if not e.isAutoRepeat():
                self._space = False
                if self._pan_from is None:
                    self.viewport().setCursor(Qt.ArrowCursor)
            return True
        elif t == QEvent.ApplicationDeactivate and self._space:
            self._space = False
            if self._pan_from is None:
                self.viewport().setCursor(Qt.ArrowCursor)
        return False

    def mousePressEvent(self, e) -> None:
        p = e.position().toPoint()
        if e.button() == Qt.RightButton:
            self._right_from, self._right_panned = p, False
            e.accept()
            return
        if e.button() == Qt.LeftButton and self._space:
            self._start_pan(p)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        p = e.position().toPoint()
        sp = self.mapToScene(p)
        self.mouse_moved.emit(sp.x(), sp.y())
        if self._right_from is not None and not self._right_panned and e.buttons() & Qt.RightButton \
                and (p - self._right_from).manhattanLength() >= QApplication.startDragDistance():
            self._right_panned = True
            self._start_pan(self._right_from)
        if self._pan_from is not None:
            d = p - self._pan_from
            self._pan_from = p
            hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
            hb.setValue(hb.value() - d.x())
            vb.setValue(vb.value() - d.y())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.RightButton and self._right_from is not None:
            panned = self._right_panned
            self._right_from, self._right_panned = None, False
            if panned:
                self._end_pan()
            else:
                p = e.position().toPoint()
                self._open_menu(p, self.viewport().mapToGlobal(p))
            e.accept()
            return
        if e.button() == Qt.LeftButton and self._pan_from is not None:
            self._end_pan()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        """Double-click empty space: Insert New Object there; an instance: edit its image."""
        hook = getattr(self, "double_click_hook", None)
        if e.button() != Qt.LeftButton or self._space or hook is None:
            return super().mouseDoubleClickEvent(e)
        p = e.position().toPoint()
        it = self.itemAt(p)
        while it is not None and not isinstance(it, InstanceItem):
            it = it.parentItem()
        if isinstance(it, InstanceItem) and not it.flags() & QGraphicsItem.ItemIsSelectable:
            it = None                        # on a locked layer: like empty space
        sp = self.mapToScene(p)
        e.accept()
        hook(self, it.inst if isinstance(it, InstanceItem) else None, sp.x(), sp.y())

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Delete:
            self.delete_selected()
            return
        if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(e.key(), 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(e.key(), 0)
            items = [it for it in self.scene_.selectedItems() if isinstance(it, InstanceItem)]
            for it in items:
                it.setPos(it.pos() + QPointF(dx, dy))
            self.commit_moves()
            return
        super().keyPressEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(OBJTYPE_MIME):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e) -> None:
        if not e.mimeData().hasFormat(OBJTYPE_MIME):
            return super().dropEvent(e)
        name = bytes(e.mimeData().data(OBJTYPE_MIME)).decode()
        pos = self.mapToScene(e.position().toPoint())
        self.add_instance(name, pos.x(), pos.y())
        e.acceptProposedAction()

    def contextMenuEvent(self, e) -> None:
        if e.reason() == e.Reason.Mouse:      # handled on right-button release (right-drag pans)
            e.accept()
            return
        self._open_menu(e.pos(), e.globalPos())     # the Menu key / Shift+F10
        e.accept()

    def _open_menu(self, pos, global_pos) -> None:
        hook = getattr(self, "menu_hook", None)
        if hook is None:
            return
        it = self.itemAt(pos)
        while it is not None and not isinstance(it, InstanceItem):
            it = it.parentItem()
        if isinstance(it, InstanceItem) and not it.isSelected() and it.flags() & QGraphicsItem.ItemIsSelectable:
            self.scene_.clearSelection()
            it.setSelected(True)
        hook(self, self.mapToScene(pos), global_pos)

    def add_instance(self, type_name: str, x: float, y: float) -> None:
        """Drop an object type from the Objects / Projects bar: a new instance with the latest
        values of an existing one, or the plugin's defaults (like Construct 2)."""
        from ..model import edit as E
        ot = self.ctx.c2.object_type(type_name)
        if ot is None:
            return
        if E.is_singleglobal(self.ctx.catalog, ot.plugin):
            QMessageBox.information(self, "Add instance", f"'{type_name}' is a single global object: it is "
                                    "available everywhere and has no instances to place.")
            return
        from .editors import do_edit
        uid = do_edit(self.ctx, self, f"Add {type_name}",       # with its container, if it has one
                      lambda: E.place_instance(self.ctx.c2, self.ctx.catalog, self.layout.name, self.current_layer,
                                               type_name, x, y))
        if uid is not None:
            self._select_after_rebuild = {uid}

    def set_layer_locked(self, name: str, locked: bool) -> None:
        (self.locked_layers.add if locked else self.locked_layers.discard)(name)
        for it in self.items_by_uid.values():
            if it.layer_name == name:
                if locked:
                    it.setSelected(False)
                it.setFlag(QGraphicsItem.ItemIsSelectable, not locked)
                it.setFlag(QGraphicsItem.ItemIsMovable, not locked)

    def set_snap(self, on: bool) -> None:
        self.snap = on

    def set_show_grid(self, on: bool) -> None:
        self.show_grid = on
        self.scene_.update()

    def set_layer_hidden(self, name: str, hidden: bool) -> None:
        (self.hidden_layers.add if hidden else self.hidden_layers.discard)(name)
        for it in self.items_by_uid.values():
            if it.layer_name == name:
                it.setVisible(not hidden)
