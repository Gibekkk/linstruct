"""The event sheet editor: a painted, Construct 2 style block view.

Events are drawn as blocks (number margin, conditions on the left, actions on
the right, sub-events indented below), with object icons on every condition
and action and inline icons wherever an object is referenced. Everything is
edited in place: double-click to add/edit, drag events/conditions/actions to
move them (Ctrl: copy), and the Construct 2 hotkeys work.

The XML stays the single source of truth: every edit is an undo command and
the view re-lays itself out from the XML afterwards.
"""
from __future__ import annotations

import bisect
import copy
import html
import random
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

from PySide6.QtCore import QMimeData, QPointF, QRectF, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAbstractTextDocumentLayout, QColor, QCursor, QFont, QFontMetricsF, QImage,
                           QPainter, QPalette, QPen, QTextDocument, QTextOption, QUndoCommand)
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QDialog, QMenu, QMessageBox, QWidget)

from ..model.aces import CMP, Catalog, param_display
from ..model.c2 import EventSheet, new_sid, proj_sids
from .ace_dialogs import (AceIndex, AceWizard, CommentDialog, GroupDialog, ParamPage, VariableDialog,
                          is_trigger)
from .context import Context, InsertElement, RemoveElement, SetAttr, SetText
from . import icons

ROLE = Qt.UserRole
CLIP_MIME = "application/x-linstruct-events"

# ---- look (Construct 2 proportions; colours come from the theme, see theme.event_colors) --------------
C = {
    "bg": "#1d1f22", "cond": "#2c2f33", "act": "#272a2e", "border": "#3d4147", "num_bg": "#222427",
    "num_fg": "#8b9099", "text": "#dde1e6", "dim": "#80868f", "sel": "#2e5f93", "sel_row": "#3a73b0",
    "hover": "#34383d", "group": "#34475f", "group_off": "#3b3d40", "group_fg": "#eaf0f8",
    "comment": "#4a4530", "comment_fg": "#f1e6b2", "comment_border": "#6c6542", "var": "#262c33",
    "link": "#72aee8", "str": "#e7b878", "drop": "#f0a030", "strip": "#3a3f46", "or": "#c792ea",
    "red": "#d05050", "desc": "#aab4c2", "icon_backdrop": "#4a5058", "toggle": "#aeb4bc",
}
NUM_W = 34
INDENT = 18
PAD = 4
MIN_ROW = 22
ICON = 16


def _q(name: str) -> str:
    return quote(name, safe="")


class IconDoc(QTextDocument):
    """Rich text with inline object/behavior icons (obj:<name>, beh:<id>)."""

    def __init__(self, view: "EventSheetView"):
        super().__init__()
        self.view = view

    def loadResource(self, kind: int, url: QUrl):
        s = url.toString()
        if s.startswith("obj:"):
            return icons.type_pixmap(self.view.ctx.c2, unquote(s[4:]), ICON).toImage()
        if s.startswith("beh:"):
            return icons.behavior_pixmap(ICON, unquote(s[4:])).toImage()
        return super().loadResource(kind, url)


class ReplaceElement(QUndoCommand):
    def __init__(self, ctx: Context, rel: str, parent: ET.Element, old: ET.Element, new: ET.Element, label: str):
        super().__init__(label)
        self.ctx, self.rel, self.parent, self.old, self.new = ctx, rel, parent, old, new
        self.index = list(parent).index(old)

    def redo(self) -> None:
        self.parent.remove(self.old)
        self.parent.insert(self.index, self.new)
        self.ctx.touch(self.rel)

    def undo(self) -> None:
        self.parent.remove(self.new)
        self.parent.insert(self.index, self.old)
        self.ctx.touch(self.rel)


# ---- layout model ---------------------------------------------------------------------------------

@dataclass
class Row:
    el: ET.Element
    kind: str                     # "condition" / "action"
    rect: QRectF = field(default_factory=QRectF)
    doc: QTextDocument | None = None
    who: str = ""
    flags: set = field(default_factory=set)
    or_after: bool = False        # draw an "or" separator after this condition


@dataclass
class Node:
    el: ET.Element
    parent: ET.Element            # the container element it lives in
    depth: int
    kind: str                     # block, group, comment, variable, include, other
    rect: QRectF = field(default_factory=QRectF)          # own area (without children)
    span: QRectF = field(default_factory=QRectF)          # own area + children
    number: int = 0
    conds: list[Row] = field(default_factory=list)
    acts: list[Row] = field(default_factory=list)
    cond_rect: QRectF = field(default_factory=QRectF)
    act_rect: QRectF = field(default_factory=QRectF)
    add_action: QRectF = field(default_factory=QRectF)
    toggle: QRectF = field(default_factory=QRectF)
    doc: QTextDocument | None = None
    children: list["Node"] = field(default_factory=list)
    collapsed: bool = False


@dataclass
class Hit:
    area: str                     # see EventSheetView.hit()
    node: Node | None = None
    row: Row | None = None


def child_container(el: ET.Element) -> ET.Element | None:
    if el.tag in ("event-block", "event-group"):
        return el.find("sub-events")
    return None


def fresh_sids(el: ET.Element, used: set[str]) -> ET.Element:
    for e in el.iter():
        if e.get("sid"):
            while True:
                s = str(random.randint(10**14, 10**15 - 1))
                if s not in used:
                    break
            used.add(s)
            e.set("sid", s)
    return el


class EventSheetView(QAbstractScrollArea):
    selection_changed = Signal(object)

    def __init__(self, ctx: Context, sheet: EventSheet, catalog: Catalog):
        super().__init__()
        self.ctx, self.sheet, self.catalog = ctx, sheet, catalog
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.verticalScrollBar().setSingleStep(24)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        settings = QSettings("Linstruct", "Linstruct")
        self.split = float(settings.value("event_split", 0.42))
        self.zoom = float(settings.value("event_zoom", 1.0))
        self.sel: list[ET.Element] = []
        self.anchor: ET.Element | None = None
        self.collapsed: set[str] = set()
        self.hover: Hit | None = None
        self._press = None            # (pos, hit, modifiers)
        self._drag = None             # dict while dragging
        self._split_drag = False
        self._docs: dict[tuple, QTextDocument] = {}
        self._pending = False
        self._autoscroll = QTimer(self)
        self._autoscroll.setInterval(30)
        self._autoscroll.timeout.connect(self._do_autoscroll)
        self._load_uistate()
        ctx.changed.connect(self._on_changed)
        self.rebuild()

    @property
    def rel(self) -> str:
        return self.sheet.rel

    def _load_uistate(self) -> None:
        rel = self.rel[:-4] + ".uistate.xml" if self.rel.endswith(".xml") else None
        if not rel or rel not in self.ctx.proj.files:
            return
        try:
            ui = self.ctx.proj.doc(rel)
        except Exception:
            return
        for e in ui.iter("event"):
            if e.get("collapsed") == "1" and e.get("sid"):
                self.collapsed.add(e.get("sid"))

    # ---- building ------------------------------------------------------------------------------
    def _on_changed(self, rel: str) -> None:
        if rel == self.rel and not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._deferred_rebuild)

    def _deferred_rebuild(self) -> None:
        self._pending = False
        import shiboken6
        if shiboken6.isValid(self) and self.sheet.rel in self.ctx.proj.files:
            self.rebuild()

    def rebuild(self) -> None:
        self.idx = AceIndex(self.ctx, self.catalog)
        f = QFont(self.font())
        f.setPointSizeF(max(6.0, f.pointSizeF() * self.zoom))
        self.tfont = f
        self.bold = QFont(f)
        self.bold.setBold(True)
        self.fm = QFontMetricsF(f)
        self.parent_of: dict[ET.Element, ET.Element] = {}
        self.owner_of: dict[ET.Element, ET.Element | None] = {self.sheet.events: None}
        self.roots: list[Node] = []
        self._num = 0
        self._build(self.sheet.events, 0, self.roots)
        # drop selections that no longer exist
        alive = set(self.parent_of)
        self.sel = [e for e in self.sel if e in alive]
        if self.anchor not in alive:
            self.anchor = None
        self.relayout()

    def _build(self, container: ET.Element, depth: int, out: list[Node]) -> None:
        for el in container:
            t = el.tag
            if t in ("conditions", "actions", "sub-events"):
                continue
            kind = {"event-block": "block", "event-group": "group", "comment": "comment",
                    "variable": "variable", "include": "include"}.get(t, "other")
            n = Node(el, container, depth, kind)
            self.parent_of[el] = container
            if kind == "block":
                self._num += 1
                n.number = self._num
                n.collapsed = (el.get("sid") or str(id(el))) in self.collapsed
                for tag, store in (("conditions", n.conds), ("actions", n.acts)):
                    c = el.find(tag)
                    if c is not None:
                        self.owner_of[c] = el
                    for r in (c if c is not None else []):
                        if r.tag in ("condition", "action"):
                            store.append(Row(r, r.tag))
                            self.parent_of[r] = c
                if el.get("any") == "1":
                    for r in n.conds[:-1]:
                        r.or_after = True
                subs = el.find("sub-events")
                if subs is not None:
                    self.owner_of[subs] = el
                    self._build(subs, depth + 1, n.children)
            elif kind == "group":
                n.collapsed = el.get("collapsed") == "1"
                inner = el.find("sub-events")
                if inner is not None:
                    self.owner_of[inner] = el
                    self._build(inner, depth + 1, n.children)
            out.append(n)

    # ---- rich text ----------------------------------------------------------------------------
    def _row_html(self, el: ET.Element) -> str:
        """Condition/action sentence with icons for referenced objects."""
        idx = self.idx
        ace = idx.ace(el)
        beh = el.get("behavior")
        params = el.findall("param")
        if ace is None or not ace.display:
            _, body = idx.parts(el)
            out = html.escape(body)
            for p in params:   # icon in front of object names we can recognise
                v = p.text or ""
                if p.get("name", "").lower() in ("object", "object to create") and v:
                    out = out.replace(html.escape(v), self._obj_html(v), 1)
            return out
        disp = ace.display
        import re as _re
        if beh:
            bid = idx.behavior_id(el.get("type", ""), beh)
            disp = disp.replace("{my}", "\x02" + beh + "\x03")
            if "\x02" not in disp:
                disp = "\x02" + beh + "\x03: " + disp
        else:
            disp = _re.sub(r"\s*\{my\}\s*", " ", disp).strip()
            disp = disp[:1].upper() + disp[1:]
        disp = _re.sub(r"</?[a-zA-Z][^>]*>", "", disp)
        parts = _re.split(r"(\{\d+\}|\{\.\.\.\}|\x02[^\x03]*\x03)", disp)
        out = []
        for part in parts:
            if not part:
                continue
            m = _re.fullmatch(r"\{(\d+)\}", part)
            if m:
                i = int(m.group(1))
                if i < len(params):
                    pd = ace.params[i] if i < len(ace.params) else None
                    out.append(self._param_html(pd, params[i].text or ""))
                continue
            if part == "{...}":
                rest = [v for p in params[len(ace.params) - 1 if ace.params else 0:] for v in (p.text or "").split("{###}")]
                out.append(", ".join(self._param_html(None, v) for v in rest if v != "") or "")
                continue
            if part.startswith("\x02"):
                name = part[1:-1]
                out.append(f'<img src="beh:{_q(bid)}" width="{ICON}" height="{ICON}"> <b>{html.escape(name)}</b>')
                continue
            out.append(html.escape(part))
        return "".join(out)

    def _obj_html(self, name: str) -> str:
        return f'<img src="obj:{_q(name)}" width="{ICON}" height="{ICON}">&nbsp;<b>{html.escape(name)}</b>'

    def _param_html(self, pd, raw: str) -> str:
        if pd is not None and pd.kind == "object" and raw:
            return self._obj_html(raw)
        if pd is not None and pd.kind in ("layout", "instancevar", "variable"):
            return f"<b>{html.escape(raw)}</b>"
        v = param_display(pd, raw)
        if pd is not None and pd.kind == "key":
            v = raw.split("(", 1)[-1].rstrip(")") if "(" in raw else raw
            return f'<span style="background:{C["strip"]}">&nbsp;{html.escape(v)}&nbsp;</span>'
        if v.startswith('"') and v.endswith('"') and len(v) >= 2:
            return f'<span style="color:{C["str"]}">{html.escape(v)}</span>'
        return html.escape(v)

    def _doc(self, key, html_text: str, width: float, color: str, font: QFont | None = None) -> QTextDocument:
        k = (key, html_text, round(width), color, self.zoom)
        d = self._docs.get(k)
        if d is None:
            d = IconDoc(self)
            d.setDocumentMargin(0)
            d.setDefaultFont(font or self.tfont)
            opt = QTextOption()
            opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
            d.setDefaultTextOption(opt)
            d.setDefaultStyleSheet(f"body {{ color: {color}; }}")
            d.setHtml(f'<body style="color:{color}">{html_text}</body>')
            d.setTextWidth(max(20.0, width))
            self._docs[k] = d
        return d

    # ---- geometry -----------------------------------------------------------------------------
    def content_width(self) -> float:
        return max(520.0, float(self.viewport().width()))

    def split_x(self) -> float:
        W = self.content_width()
        return NUM_W + (W - NUM_W) * self.split

    def relayout(self) -> None:
        if len(self._docs) > 6000:
            self._docs.clear()
        W = self.content_width()
        # object name column: wide enough for the longest object name used here
        names = {"System"}
        for el in self.parent_of:
            if el.tag in ("condition", "action"):
                names.add(el.get("type", ""))
        self.namecol = min(170.0, max(70.0, max(self.fm.horizontalAdvance(n) for n in names) + ICON + 14))
        self.row_h = max(MIN_ROW * self.zoom, self.fm.height() + 6)
        self.flat: list[Node] = []
        y = 0.0
        for n in self.roots:
            y = self._layout(n, y, W)
        self.add_event_rect = QRectF(NUM_W + 6, y + 6, self.fm.horizontalAdvance("Add event") + 30, self.row_h)
        self.total_h = y + self.row_h + 40
        self._tops = [n.rect.top() for n in self.flat]
        vs = self.verticalScrollBar()
        vs.setPageStep(self.viewport().height())
        vs.setRange(0, max(0, int(self.total_h - self.viewport().height())))
        self.viewport().update()

    def _layout(self, n: Node, y: float, W: float) -> float:
        x0 = NUM_W + n.depth * INDENT
        sx = max(self.split_x(), x0 + 150)
        self.flat.append(n)
        rh = self.row_h
        if n.kind == "block":
            cy = y + 1
            cw = sx - x0
            for r in n.conds:
                r.who = r.el.get("type", "")
                r.flags = self.idx.flags(r.el)
                tw = cw - self.namecol - 2 * PAD - 14
                r.doc = self._doc(id(r.el), self._row_html(r.el), tw, C["text"])
                h = max(rh, r.doc.size().height() + 6)
                r.rect = QRectF(x0, cy, cw, h)
                cy += h + (self.fm.height() * 0.9 if r.or_after else 0)
            ay = y + 1
            aw = W - sx
            for r in n.acts:
                r.who = r.el.get("type", "")
                tw = aw - self.namecol - 2 * PAD
                r.doc = self._doc(id(r.el), self._row_html(r.el), tw, C["text"])
                h = max(rh, r.doc.size().height() + 6)
                r.rect = QRectF(sx, ay, aw, h)
                ay += h
            n.add_action = QRectF(sx + PAD + 2, ay, self.fm.horizontalAdvance("Add action") + 24, rh)
            ay += rh
            h = max(cy, ay, y + rh) - y + 2
            n.rect = QRectF(x0, y, W - x0, h)
            n.cond_rect = QRectF(x0, y, sx - x0, h)
            n.act_rect = QRectF(sx, y, W - sx, h)
        elif n.kind == "group":
            title = html.escape(n.el.get("title", ""))
            desc = n.el.get("description", "")
            off = n.el.get("inactive") == "1"
            txt = f"<b>{title}</b>" + (f'&nbsp;&nbsp;<span style="color:{C["desc"]}">{html.escape(desc)}</span>' if desc else "") + \
                (f' &nbsp;<i style="color:{C["dim"]}">(inactive)</i>' if off else "")
            n.doc = self._doc(id(n.el), txt, W - x0 - 30, C["group_fg"])
            h = max(rh + 4, n.doc.size().height() + 8)
            n.rect = QRectF(x0, y, W - x0, h)
        elif n.kind == "comment":
            n.doc = self._doc(id(n.el), html.escape(n.el.text or "").replace("\n", "<br>"), W - x0 - 2 * PAD - 8,
                              C["comment_fg"])
            h = max(rh, n.doc.size().height() + 8)
            n.rect = QRectF(x0, y, W - x0, h)
        else:
            n.doc = self._doc(id(n.el), self._misc_html(n), W - x0 - 2 * PAD - ICON - 8, C["text"])
            h = max(rh, n.doc.size().height() + 6)
            n.rect = QRectF(x0, y, W - x0, h)
        n.toggle = QRectF(x0 - 14, y + 5, 11, 11) if (n.children or n.kind == "group") else QRectF()
        y = n.rect.bottom() + 1
        if n.children and not n.collapsed:
            for c in n.children:
                y = self._layout(c, y, W)
        elif n.collapsed and n.children:
            y += 0
        n.span = QRectF(x0, n.rect.top(), W - x0, y - n.rect.top())
        return y + (2 if n.depth == 0 else 0)

    def _misc_html(self, n: Node) -> str:
        el = n.el
        if n.kind == "variable":
            kind = "Constant" if el.get("constant") == "1" else (
                "Static" if el.get("static") == "1" else ("Global" if n.depth == 0 else "Local"))
            val = el.text or ""
            if el.get("type") == "text":
                val = f'<span style="color:{C["str"]}">"{html.escape(val)}"</span>'
            else:
                val = html.escape(val)
            cm = el.get("comment", "")
            return (f'<span style="color:{C["dim"]}">{kind} {html.escape(el.get("type", "number"))}</span> '
                    f'<b>{html.escape(el.get("name", ""))}</b> = {val}'
                    + (f'&nbsp;&nbsp;<i style="color:{C["dim"]}">{html.escape(cm)}</i>' if cm else ""))
        if n.kind == "include":
            return f'Include event sheet <b>{html.escape(el.text or "")}</b>'
        return html.escape(f"<{el.tag}>")

    # ---- painting -----------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing, False)
        top = self.verticalScrollBar().value()
        vh = self.viewport().height()
        W = self.content_width()
        p.fillRect(self.viewport().rect(), QColor(C["bg"]))
        p.translate(0, -top)
        p.fillRect(QRectF(0, top, NUM_W, vh), QColor(C["num_bg"]))
        sel = set(self.sel)
        # nesting strips for every node whose children are visible
        for n in self.flat:
            if n.children and not n.collapsed and n.span.bottom() >= top and n.span.top() <= top + vh:
                x0 = n.rect.left()
                col = C["strip"] if n.kind == "block" else (C["group"] if n.el.get("inactive") != "1" else C["group_off"])
                p.fillRect(QRectF(x0, n.rect.bottom(), INDENT - 3, n.span.bottom() - n.rect.bottom()), QColor(col))
        i0 = max(0, bisect.bisect_right(self._tops, top) - 1)
        for n in self.flat[i0:]:
            if n.rect.top() > top + vh:
                break
            if n.rect.bottom() < top:
                continue
            self._paint_node(p, n, n.el in sel, sel)
        # "Add event" link
        r = self.add_event_rect
        hov = self.hover is not None and self.hover.area == "add_event"
        p.setFont(self.tfont)
        p.setPen(QColor(C["link"]))
        f = QFont(self.tfont)
        f.setUnderline(hov)
        p.setFont(f)
        p.drawText(r.adjusted(18, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, "Add event")
        p.drawText(QRectF(r.left(), r.top(), 16, r.height()), Qt.AlignCenter, "+")
        if self._drag and self._drag.get("indicator"):
            x1, y1, x2 = self._drag["indicator"]
            p.setPen(QPen(QColor(C["drop"]), 3))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y1))
            p.setBrush(QColor(C["drop"]))
            p.drawEllipse(QPointF(x1, y1), 4, 4)
            p.setBrush(Qt.NoBrush)
        p.end()

    def _paint_node(self, p: QPainter, n: Node, selected: bool, sel: set) -> None:
        r = n.rect
        p.setBrush(Qt.NoBrush)
        W = r.right()
        disabled = n.el.get("disabled") == "1" or self._inside_disabled(n)
        if disabled:
            p.setOpacity(0.45)
        if n.kind == "block":
            p.fillRect(n.cond_rect, QColor(C["sel"] if selected else C["cond"]))
            p.fillRect(n.act_rect, QColor(C["sel"] if selected else C["act"]))
            if self.hover and self.hover.node is n and self.hover.area in ("cond_blank", "number") and not selected:
                p.fillRect(n.cond_rect, QColor(C["hover"]))
            # rows
            for row in n.conds + n.acts:
                self._paint_row(p, row, row.el in sel)
            # "Add action"
            hov = self.hover is not None and self.hover.node is n and self.hover.area == "add_action"
            f = QFont(self.tfont)
            f.setUnderline(hov)
            p.setFont(f)
            p.setPen(QColor(C["link"]))
            p.drawText(n.add_action, Qt.AlignVCenter | Qt.AlignLeft, "Add action")
            p.setPen(QPen(QColor(C["border"]), 1))
            p.drawRect(r.adjusted(0, 0, -1, 0))
            p.drawLine(QPointF(n.act_rect.left(), r.top()), QPointF(n.act_rect.left(), r.bottom()))
            # event number
            p.setPen(QColor(C["num_fg"]))
            p.setFont(self.tfont)
            p.drawText(QRectF(0, r.top(), NUM_W - 4, self.row_h), Qt.AlignRight | Qt.AlignVCenter, str(n.number))
            if disabled:
                p.setPen(QPen(QColor(C["red"]), 1.5))
                p.drawLine(QPointF(r.left(), r.center().y()), QPointF(W, r.center().y()))
        elif n.kind == "group":
            off = n.el.get("inactive") == "1"
            p.fillRect(r, QColor(C["sel"] if selected else (C["group_off"] if off else C["group"])))
            n.doc.drawContents(_at(p, r.left() + 20, r.top() + (r.height() - n.doc.size().height()) / 2))
            p.restore()
            p.setPen(QPen(QColor(C["border"]), 1))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        elif n.kind == "comment":
            p.fillRect(r, QColor(C["sel"] if selected else C["comment"]))
            p.setPen(QPen(QColor(C["comment_border"]), 1))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            n.doc.drawContents(_at(p, r.left() + PAD + 4, r.top() + 4))
            p.restore()
        else:
            p.fillRect(r, QColor(C["sel"] if selected else C["var"]))
            p.setPen(QPen(QColor(C["border"]), 1))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            badge = icons.badge("V" if n.kind == "variable" else "I", "#4f7aa8" if n.kind == "variable" else "#7a6aa8", ICON)
            p.drawPixmap(int(r.left() + PAD), int(r.top() + (self.row_h - ICON) / 2), badge)
            n.doc.drawContents(_at(p, r.left() + PAD + ICON + 6, r.top() + 3))
            p.restore()
        if not n.toggle.isNull():
            self._paint_toggle(p, n)
        p.setOpacity(1.0)

    def _inside_disabled(self, n: Node) -> bool:
        el = self.owner_of.get(n.parent)
        while el is not None:
            if el.get("disabled") == "1":
                return True
            el = self.owner_of.get(self.parent_of.get(el))
        return False

    def _paint_toggle(self, p: QPainter, n: Node) -> None:
        t = n.toggle
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["toggle"]))
        from PySide6.QtGui import QPolygonF
        if n.collapsed:
            poly = QPolygonF([QPointF(t.left() + 2, t.top()), QPointF(t.right(), t.center().y()), QPointF(t.left() + 2, t.bottom())])
        else:
            poly = QPolygonF([QPointF(t.left(), t.top() + 2), QPointF(t.right(), t.top() + 2), QPointF(t.center().x(), t.bottom())])
        p.drawPolygon(poly)
        p.setBrush(Qt.NoBrush)
        p.setRenderHint(QPainter.Antialiasing, False)

    def _paint_row(self, p: QPainter, row: Row, selected: bool) -> None:
        r = row.rect
        if selected:
            p.fillRect(r.adjusted(1, 0, -1, 0), QColor(C["sel_row"]))
        elif self.hover and self.hover.row is row:
            p.fillRect(r.adjusted(1, 0, -1, 0), QColor(C["hover"]))
        rd = row.el.get("disabled") == "1"
        if rd:
            p.setOpacity(0.45)
        x = r.left() + PAD
        if row.kind == "condition":   # marker column: trigger / inverted / loop
            g = "trigger" if "trigger" in row.flags else ("loop" if "loop" in row.flags else None)
            if g:
                p.drawPixmap(int(x), int(r.top() + (self.row_h - 12) / 2), icons.glyph(g, 12))
            x += 14
        iy = int(r.top() + (self.row_h - ICON) / 2)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["icon_backdrop"]))     # backdrop: dark plugin icons stay readable
        p.drawRoundedRect(QRectF(x - 1.5, iy - 1.5, ICON + 3, ICON + 3), 3, 3)
        p.setBrush(Qt.NoBrush)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.drawPixmap(int(x), iy, icons.type_pixmap(self.ctx.c2, row.who, ICON))
        p.setFont(self.tfont)
        p.setPen(QColor(C["text"]))
        name_r = QRectF(x + ICON + 4, r.top(), self.namecol - ICON - 8, self.row_h)
        p.drawText(name_r, Qt.AlignVCenter | Qt.AlignLeft,
                   self.fm.elidedText(row.who, Qt.ElideRight, name_r.width()))
        tx = r.left() + PAD + (14 if row.kind == "condition" else 0) + self.namecol
        if row.el.get("inverted") == "1":
            p.drawPixmap(int(tx - 2), int(r.top() + (self.row_h - 12) / 2), icons.glyph("inverted", 12))
            tx += 13
        row.doc.drawContents(_at(p, tx, r.top() + 3))
        p.restore()
        if rd:
            p.setPen(QPen(QColor(C["red"]), 1.2))
            p.drawLine(QPointF(r.left() + 2, r.center().y()), QPointF(r.right() - 2, r.center().y()))
            p.setOpacity(1.0)
        if row.or_after:
            p.setPen(QColor(C["or"]))
            f = QFont(self.tfont)
            f.setItalic(True)
            p.setFont(f)
            p.drawText(QRectF(r.left(), r.bottom(), r.width(), self.fm.height() * 0.9), Qt.AlignCenter, "— or —")

    # ---- hit testing ----------------------------------------------------------------------------
    def to_content(self, pos) -> QPointF:
        return QPointF(pos.x(), pos.y() + self.verticalScrollBar().value())

    def hit(self, pos) -> Hit:
        """Areas: toggle, number, cond_row, act_row, cond_blank, act_blank, add_action,
        group, comment, variable, include, add_event, none."""
        pt = self.to_content(pos)
        if self.add_event_rect.contains(pt):
            return Hit("add_event")
        i = bisect.bisect_right(self._tops, pt.y()) - 1
        for n in self.flat[max(0, i - 1):i + 2]:
            if not n.toggle.isNull() and n.toggle.adjusted(-3, -3, 3, 3).contains(pt):
                return Hit("toggle", n)
            if not (n.rect.top() <= pt.y() <= n.rect.bottom()):
                continue
            if pt.x() < NUM_W and n.kind == "block":
                return Hit("number", n)
            if not n.rect.contains(pt) and pt.x() >= n.rect.left():
                continue
            if pt.x() < n.rect.left():
                return Hit("number" if n.kind == "block" else n.kind, n)
            if n.kind == "block":
                for row in n.conds:
                    if row.rect.contains(pt):
                        return Hit("cond_row", n, row)
                for row in n.acts:
                    if row.rect.contains(pt):
                        return Hit("act_row", n, row)
                if n.add_action.contains(pt):
                    return Hit("add_action", n)
                return Hit("cond_blank" if pt.x() < n.act_rect.left() else "act_blank", n)
            return Hit(n.kind if n.kind in ("group", "comment", "variable", "include") else "include", n)
        return Hit("none")

    def node_of(self, el: ET.Element) -> Node | None:
        for n in self.flat:
            if n.el is el:
                return n
        return None

    def _near_split(self, pos) -> bool:
        pt = self.to_content(pos)
        h = self.hit(pos)
        return h.node is not None and h.node.kind == "block" and abs(pt.x() - h.node.act_rect.left()) <= 3

    # ---- events --------------------------------------------------------------------------------
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.relayout()

    def scrollContentsBy(self, dx, dy) -> None:
        self.viewport().update()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            steps = e.angleDelta().y() / 120.0
            self.set_zoom(self.zoom * (1.1 ** steps))
            return
        d = e.pixelDelta().y() if not e.pixelDelta().isNull() else e.angleDelta().y() / 120.0 * self.row_h * 3
        vs = self.verticalScrollBar()
        vs.setValue(int(vs.value() - d))
        e.accept()

    def set_zoom(self, z: float) -> None:
        self.zoom = min(2.5, max(0.6, z))
        QSettings("Linstruct", "Linstruct").setValue("event_zoom", self.zoom)
        self._docs.clear()
        self.rebuild()

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        if e.button() == Qt.LeftButton and self._near_split(e.position()):
            self._split_drag = True
            return
        h = self.hit(e.position())
        if e.button() == Qt.LeftButton:
            if h.area == "toggle":
                self.toggle_collapse(h.node)
                return
            if h.area == "add_event":
                self.add_event(at_end=True)
                return
            if h.area == "add_action":
                self._select([h.node.el])
                self.add_action(h.node)
                return
            el = h.row.el if h.row else (h.node.el if h.node else None)
            if el is None:
                self._select([])
                return
            mods = e.modifiers()
            if el not in self.sel or mods & (Qt.ControlModifier | Qt.ShiftModifier):
                self._click_select(el, mods)
            self._press = (e.position(), h, mods)
        elif e.button() == Qt.RightButton:
            el = h.row.el if h.row else (h.node.el if h.node else None)
            if el is not None and el not in self.sel:
                self._select([el])
            elif el is None:
                self._select([])

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        if self._split_drag:
            W = self.content_width()
            self.split = min(0.8, max(0.15, (pos.x() - NUM_W) / (W - NUM_W)))
            self._docs.clear()
            self.relayout()
            return
        if self._press and not self._drag and (e.buttons() & Qt.LeftButton):
            if (pos - self._press[0]).manhattanLength() >= QApplication.startDragDistance():
                self._start_drag()
        if self._drag:
            self._update_drag(pos, e.modifiers())
            return
        h = self.hit(pos)
        self.viewport().setCursor(Qt.SplitHCursor if self._near_split(pos) else
                                  (Qt.PointingHandCursor if h.area in ("add_action", "add_event", "toggle") else Qt.ArrowCursor))
        if (self.hover is None) != (h is None) or self.hover is None or \
                (self.hover.area, self.hover.node, self.hover.row) != (h.area, h.node, h.row):
            self.hover = h
            self.viewport().update()

    def mouseReleaseEvent(self, e) -> None:
        if self._split_drag:
            self._split_drag = False
            QSettings("Linstruct", "Linstruct").setValue("event_split", self.split)
            return
        if self._drag:
            self._finish_drag(e.modifiers())
        self._press = None

    def leaveEvent(self, _e) -> None:
        self.hover = None
        self.viewport().update()

    def mouseDoubleClickEvent(self, e) -> None:
        h = self.hit(e.position())
        if h.area == "none":
            self.add_event(at_end=True)
        elif h.area in ("cond_row", "act_row"):
            self.edit_row(h.row.el)
        elif h.area == "cond_blank":
            self.add_condition(h.node)
        elif h.area == "act_blank":
            self.add_action(h.node)
        elif h.area == "group":
            self.edit_group(h.node.el)
        elif h.area == "comment":
            self.edit_comment(h.node.el)
        elif h.area == "variable":
            self.edit_variable(h.node.el)
        elif h.area == "number" and h.node.children:
            self.toggle_collapse(h.node)

    def keyPressEvent(self, e) -> None:
        k, mods = e.key(), e.modifiers()
        plain = not (mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
        acts = {Qt.Key_E: self.add_event, Qt.Key_S: self.add_sub_event, Qt.Key_B: self.add_sub_event,
                Qt.Key_C: self.add_condition, Qt.Key_A: self.add_action, Qt.Key_Q: self.add_comment,
                Qt.Key_G: self.add_group, Qt.Key_V: self.add_variable, Qt.Key_D: self.toggle_disabled,
                Qt.Key_I: self.invert_selected, Qt.Key_Y: self.toggle_or, Qt.Key_R: self.replace_object,
                Qt.Key_X: self.delete_selected}
        if plain and k in acts:
            acts[k]()
            return
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.edit_selected()
        elif k in (Qt.Key_Up, Qt.Key_Down):
            self._step(-1 if k == Qt.Key_Up else 1, bool(mods & Qt.ShiftModifier))
        elif k in (Qt.Key_Left, Qt.Key_Right):
            n = self.node_of(self.sel[0]) if self.sel else None
            if n is not None and n.children and n.collapsed == (k == Qt.Key_Right):
                self.toggle_collapse(n)
        elif k == Qt.Key_Home:
            self.verticalScrollBar().setValue(0)
        elif k == Qt.Key_End:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
        elif k == Qt.Key_PageDown:
            self.verticalScrollBar().triggerAction(self.verticalScrollBar().SliderPageStepAdd)
        elif k == Qt.Key_PageUp:
            self.verticalScrollBar().triggerAction(self.verticalScrollBar().SliderPageStepSub)
        else:
            super().keyPressEvent(e)

    # ---- selection -------------------------------------------------------------------------------
    def _select(self, els: list[ET.Element]) -> None:
        self.sel = list(els)
        self.anchor = els[0] if els else None
        self.viewport().update()
        self.selection_changed.emit(self.sel[0] if len(self.sel) == 1 else None)

    def _click_select(self, el: ET.Element, mods) -> None:
        same_kind = lambda a, b: (a.tag in ("condition", "action")) == (b.tag in ("condition", "action")) and \
            (a.tag == b.tag or a.tag not in ("condition", "action"))
        if mods & Qt.ShiftModifier and self.anchor is not None and self.parent_of.get(self.anchor) is self.parent_of.get(el):
            sib = [c for c in self.parent_of[el] if c in self.parent_of]
            i, j = sib.index(self.anchor), sib.index(el)
            lo, hi = min(i, j), max(i, j)
            self.sel = sib[lo:hi + 1]
        elif mods & Qt.ControlModifier and self.sel and same_kind(self.sel[0], el):
            if el in self.sel:
                self.sel.remove(el)
            else:
                self.sel.append(el)
        else:
            self.sel = [el]
            self.anchor = el
        self.viewport().update()
        self.selection_changed.emit(self.sel[0] if len(self.sel) == 1 else None)

    def _step(self, d: int, extend: bool) -> None:
        order = [n.el for n in self.flat]
        if not order:
            return
        cur = self.sel[-1] if self.sel else None
        if cur is not None and cur.tag in ("condition", "action"):
            cur = self._block_of(cur)
        i = order.index(cur) if cur in order else (-1 if d > 0 else len(order))
        j = min(len(order) - 1, max(0, i + d))
        self._select([order[j]])
        self.ensure_visible(self.node_of(order[j]).rect)

    def ensure_visible(self, r: QRectF) -> None:
        vs = self.verticalScrollBar()
        top, vh = vs.value(), self.viewport().height()
        if r.top() < top:
            vs.setValue(int(r.top() - 10))
        elif r.bottom() > top + vh:
            vs.setValue(int(r.bottom() - vh + 10))

    def _block_of(self, el: ET.Element) -> ET.Element | None:
        """The event block a condition/action (or the element itself) belongs to."""
        if el.tag in ("condition", "action"):
            return self.owner_of.get(self.parent_of.get(el))
        return el

    def selected_nodes(self) -> list[ET.Element]:
        return [e for e in self.sel if e.tag not in ("condition", "action")]

    def selected_rows(self) -> list[ET.Element]:
        return [e for e in self.sel if e.tag in ("condition", "action")]

    def _current_block(self) -> ET.Element | None:
        for e in reversed(self.sel):
            b = self._block_of(e)
            if b is not None and b.tag == "event-block":
                return b
        return None

    # ---- collapse ---------------------------------------------------------------------------------
    def toggle_collapse(self, n: Node) -> None:
        if n.kind == "group":   # stored in the event sheet itself, like Construct 2
            if n.el.get("collapsed") == "1":
                n.el.attrib.pop("collapsed", None)
            else:
                n.el.set("collapsed", "1")
            self.ctx.proj.mark_dirty(self.rel)
            n.collapsed = n.el.get("collapsed") == "1"
        else:
            key = n.el.get("sid") or str(id(n.el))
            if key in self.collapsed:
                self.collapsed.discard(key)
            else:
                self.collapsed.add(key)
            n.collapsed = key in self.collapsed
        self.relayout()

    def collapse_all(self) -> None:
        for n in self._all_nodes():
            if n.children and not n.collapsed:
                if n.kind == "block":
                    self.collapsed.add(n.el.get("sid") or str(id(n.el)))
                    n.collapsed = True
        self.relayout()

    def expand_all(self) -> None:
        self.collapsed.clear()
        for n in self._all_nodes():
            if n.kind == "block":
                n.collapsed = False
        self.relayout()

    def _all_nodes(self):
        stack = list(self.roots)
        while stack:
            n = stack.pop()
            yield n
            stack.extend(n.children)

    # ---- editing helpers ----------------------------------------------------------------------------
    def push(self, cmd) -> None:
        self.ctx.undo.push(cmd)

    def _scope_vars(self, el: ET.Element | None) -> list[str]:
        names: list[str] = []
        cont = self.parent_of.get(el) if el is not None else None
        while cont is not None:
            names += [v.get("name", "") for v in cont.findall("variable")]
            owner = self.owner_of.get(cont)
            cont = self.parent_of.get(owner) if owner is not None else None
        if el is not None and el.tag == "event-block":
            subs = el.find("sub-events")
            if subs is not None:
                names += [v.get("name", "") for v in subs.findall("variable")]
        return names

    def _ensure(self, block: ET.Element, tag: str) -> ET.Element:
        """conditions / actions / sub-events child of a block (created in C2's order, undoable)."""
        c = block.find(tag)
        if c is None:
            c = ET.Element(tag)
            order = ["conditions", "actions", "sub-events"]
            idx = sum(1 for x in block if x.tag in order[:order.index(tag)])
            self.push(InsertElement(self.ctx, self.rel, block, c, idx, "Add"))
        return c

    def _new_block(self) -> ET.Element:
        b = ET.Element("event-block", {"sid": new_sid(self.ctx.proj)})
        ET.SubElement(b, "conditions")
        ET.SubElement(b, "actions")
        return b

    def _insert_point(self, at_end: bool = False) -> tuple[ET.Element, int]:
        """After the selected event (same level), else at the end of the sheet."""
        nodes = self.selected_nodes() or [b for b in (self._current_block(),) if b is not None]
        if at_end or not nodes:
            ev = self.sheet.events
            return ev, len(ev)
        el = nodes[-1]
        parent = self.parent_of[el]
        return parent, list(parent).index(el) + 1

    def _after_change_select(self, el: ET.Element) -> None:
        def go():
            import shiboken6
            if not shiboken6.isValid(self):
                return
            if el in self.parent_of:
                self._select([el])
                n = self.node_of(el) if el.tag not in ("condition", "action") else self.node_of(self._block_of(el))
                if n is not None:
                    self.ensure_visible(n.rect)
        QTimer.singleShot(0, go)

    # ---- add ------------------------------------------------------------------------------------------
    def _pick(self, kind: str, scope_el: ET.Element | None, obj: str | None = None) -> ET.Element | None:
        d = AceWizard(self, self.idx, kind, scope_vars=self._scope_vars(scope_el), obj=obj)
        if d.exec() == QDialog.Accepted:
            return d.result_el
        return None

    def add_event(self, at_end: bool = False) -> None:
        parent, index = self._insert_point(at_end)
        c = self._pick("condition", parent[index - 1] if index and len(parent) else None)
        if c is None:
            return
        b = self._new_block()
        b.find("conditions").append(c)
        self.push(InsertElement(self.ctx, self.rel, parent, b, index, "Add event"))
        self._after_change_select(b)

    def add_sub_event(self) -> None:
        target = (self.selected_nodes() or [self._current_block()])[-1] if (self.sel) else None
        if target is None or target.tag not in ("event-block", "event-group"):
            return self.add_event()
        c = self._pick("condition", target)
        if c is None:
            return
        b = self._new_block()
        b.find("conditions").append(c)
        self.ctx.undo.beginMacro("Add sub-event")
        subs = self._ensure(target, "sub-events")
        self.push(InsertElement(self.ctx, self.rel, subs, b, len(subs), "Add sub-event"))
        self.ctx.undo.endMacro()
        n = self.node_of(target)
        if n is not None and n.collapsed:
            self.toggle_collapse(n)
        self._after_change_select(b)

    def add_condition(self, node: Node | None = None) -> None:
        block = node.el if node is not None else self._current_block()
        if block is None:
            return self.add_event()
        c = self._pick("condition", block)
        if c is None:
            return
        self.ctx.undo.beginMacro("Add condition")
        conds = self._ensure(block, "conditions")
        rows = self.selected_rows()
        idx = len(conds)
        if rows and self.parent_of.get(rows[-1]) is conds:
            idx = list(conds).index(rows[-1]) + 1
        self.push(InsertElement(self.ctx, self.rel, conds, c, idx, "Add condition"))
        self.ctx.undo.endMacro()
        self._after_change_select(c)

    def add_action(self, node: Node | None = None) -> None:
        block = node.el if node is not None else self._current_block()
        if block is None:
            return
        a = self._pick("action", block)
        if a is None:
            return
        self.ctx.undo.beginMacro("Add action")
        acts = self._ensure(block, "actions")
        rows = self.selected_rows()
        idx = len(acts)
        if rows and self.parent_of.get(rows[-1]) is acts:
            idx = list(acts).index(rows[-1]) + 1
        self.push(InsertElement(self.ctx, self.rel, acts, a, idx, "Add action"))
        self.ctx.undo.endMacro()
        self._after_change_select(a)

    def add_comment(self) -> None:
        d = CommentDialog(self, "")
        if d.exec() != QDialog.Accepted or not d.text():
            return
        c = ET.Element("comment")
        c.text = d.text()
        parent, index = self._insert_point()
        self.push(InsertElement(self.ctx, self.rel, parent, c, index, "Add comment"))
        self._after_change_select(c)

    def add_group(self) -> None:
        d = GroupDialog(self, None)
        if d.exec() != QDialog.Accepted:
            return
        g = ET.Element("event-group", {"description": d.desc.text(), "sid": new_sid(self.ctx.proj),
                                       "title": d.title.text().strip()})
        if not d.active.isChecked():
            g.set("inactive", "1")
        ET.SubElement(g, "sub-events")
        sel = self.selected_nodes()
        parent, index = self._insert_point()
        self.ctx.undo.beginMacro("Add group")
        # like Construct 2: selected events go into the new group
        if sel and all(self.parent_of.get(e) is parent for e in sel):
            index = min(list(parent).index(e) for e in sel)
            for e in sel:
                self.push(RemoveElement(self.ctx, self.rel, parent, e))
                g.find("sub-events").append(e)
        self.push(InsertElement(self.ctx, self.rel, parent, g, index, "Add group"))
        self.ctx.undo.endMacro()
        self._after_change_select(g)

    def add_variable(self, local: bool | None = None) -> None:
        parent, index = self._insert_point()
        is_global = parent is self.sheet.events
        existing = set(self._scope_vars(parent[index - 1] if index else None)) | {n for n, _ in self.idx.global_variables()}
        d = VariableDialog(self, None, is_global, existing)
        if d.exec() != QDialog.Accepted:
            return
        v = d.apply(ET.Element("variable"), new_sid(self.ctx.proj))
        self.push(InsertElement(self.ctx, self.rel, parent, v, index, "Add variable"))
        self._after_change_select(v)

    # ---- edit --------------------------------------------------------------------------------------
    def edit_selected(self) -> None:
        if not self.sel:
            return
        el = self.sel[0]
        if el.tag in ("condition", "action"):
            self.edit_row(el)
        elif el.tag == "event-group":
            self.edit_group(el)
        elif el.tag == "comment":
            self.edit_comment(el)
        elif el.tag == "variable":
            self.edit_variable(el)
        elif el.tag == "event-block":
            self.add_condition(self.node_of(el))

    def edit_row(self, el: ET.Element) -> None:
        d = AceWizard(self, self.idx, el.tag, el=el, scope_vars=self._scope_vars(self._block_of(el)))
        if d.exec() == QDialog.Accepted and d.result_el is not None:
            if ET.tostring(d.result_el) != ET.tostring(el):
                self.push(ReplaceElement(self.ctx, self.rel, self.parent_of[el], el, d.result_el,
                                         f"Edit {el.tag}"))
                self._after_change_select(d.result_el)

    def edit_comment(self, el: ET.Element) -> None:
        d = CommentDialog(self, el.text or "")
        if d.exec() == QDialog.Accepted and d.text() != (el.text or ""):
            self.push(SetText(self.ctx, self.rel, el, None, d.text(), "Edit comment"))

    def edit_variable(self, el: ET.Element) -> None:
        is_global = self.parent_of.get(el) is self.sheet.events
        existing = set(self._scope_vars(el)) | {n for n, _ in self.idx.global_variables()}
        d = VariableDialog(self, el, is_global, existing)
        if d.exec() == QDialog.Accepted:
            new = d.apply(copy.deepcopy(el), None)
            if ET.tostring(new) != ET.tostring(el):
                self.push(ReplaceElement(self.ctx, self.rel, self.parent_of[el], el, new, "Edit variable"))
                self._after_change_select(new)

    def edit_group(self, el: ET.Element) -> None:
        d = GroupDialog(self, el)
        if d.exec() != QDialog.Accepted:
            return
        self.ctx.undo.beginMacro("Edit group")
        if d.title.text().strip() != el.get("title", ""):
            self.push(SetAttr(self.ctx, self.rel, el, "title", d.title.text().strip(), "Rename group"))
        if d.desc.text() != el.get("description", ""):
            self.push(SetAttr(self.ctx, self.rel, el, "description", d.desc.text(), "Group description"))
        inactive = None if d.active.isChecked() else "1"
        if inactive != (el.get("inactive") if el.get("inactive") == "1" else None):
            self.push(SetAttr(self.ctx, self.rel, el, "inactive", inactive, "Group active"))
        self.ctx.undo.endMacro()

    def toggle_disabled(self) -> None:
        els = [e for e in self.sel if e.tag in ("event-block", "condition", "action")]
        if not els:
            return
        on = any(e.get("disabled") != "1" for e in els)
        self.ctx.undo.beginMacro("Toggle disabled")
        for e in els:
            self.push(SetAttr(self.ctx, self.rel, e, "disabled", "1" if on else None, "Toggle disabled"))
        self.ctx.undo.endMacro()

    def invert_selected(self) -> None:
        conds = [e for e in self.sel if e.tag == "condition"]
        if not conds:
            return
        bad = [c for c in conds if c.get("inverted") != "1" and not self.idx.can_invert(c)]
        if bad:
            QMessageBox.information(self, "Invert", "Triggers (“On …” conditions) cannot be inverted.")
            conds = [c for c in conds if c not in bad]
        if not conds:
            return
        self.ctx.undo.beginMacro("Invert")
        for c in conds:
            self.push(SetAttr(self.ctx, self.rel, c, "inverted", None if c.get("inverted") == "1" else "1", "Invert"))
        self.ctx.undo.endMacro()

    def toggle_or(self) -> None:
        b = self._current_block()
        if b is None:
            return
        self.push(SetAttr(self.ctx, self.rel, b, "any", None if b.get("any") == "1" else "1", "Toggle 'or' block"))

    def replace_object(self) -> None:
        """Swap the object of the selected conditions/actions for another of the same plugin."""
        rows = self.selected_rows()
        if not rows:
            return
        typ = rows[0].get("type", "")
        plugin = self.idx.plugin_of(typ)
        cands = [n for n in self.idx.objects()[1:] if n != typ and self.idx.plugin_of(n) == plugin]
        if typ == "System" or not cands:
            QMessageBox.information(self, "Replace object", "No other object of the same kind to replace it with.")
            return
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getItem(self, "Replace object", f"Replace {typ} with:", cands, 0, False)
        if not ok:
            return
        self.ctx.undo.beginMacro("Replace object")
        for r in rows:
            if r.get("type") == typ:
                self.push(SetAttr(self.ctx, self.rel, r, "type", name, "Replace object"))
        self.ctx.undo.endMacro()

    def delete_selected(self) -> None:
        els = [e for e in self.sel if e in self.parent_of]
        # don't delete children of elements that are deleted anyway
        els = [e for e in els if not any(self._is_inside(e, o) for o in els if o is not e)]
        if not els:
            return
        self.ctx.undo.beginMacro("Delete")
        for e in els:
            self.push(RemoveElement(self.ctx, self.rel, self.parent_of[e], e))
        self.ctx.undo.endMacro()
        self.sel = []

    def _is_inside(self, el: ET.Element, ancestor: ET.Element) -> bool:
        owner = self.owner_of.get(self.parent_of.get(el))
        while owner is not None:
            if owner is ancestor:
                return True
            owner = self.owner_of.get(self.parent_of.get(owner))
        return False

    # ---- clipboard ----------------------------------------------------------------------------------
    def copy(self) -> None:
        els = [e for e in self.sel if e in self.parent_of]
        if not els:
            return
        rows = self.selected_rows()
        kind = rows[0].tag if rows and len(rows) == len(els) else "events"
        els = rows if kind != "events" else [e for e in els if e.tag not in ("condition", "action")]
        root = ET.Element("linstruct-clip", {"kind": kind})
        for e in els:
            root.append(copy.deepcopy(e))
        md = QMimeData()
        md.setData(CLIP_MIME, ET.tostring(root, encoding="utf-8"))
        md.setText("\n".join(self.idx.text(e) if e.tag in ("condition", "action") else e.tag for e in els))
        QApplication.clipboard().setMimeData(md)

    def cut(self) -> None:
        self.copy()
        self.delete_selected()

    def paste(self) -> None:
        md = QApplication.clipboard().mimeData()
        if md is None or not md.hasFormat(CLIP_MIME):
            return
        try:
            root = ET.fromstring(bytes(md.data(CLIP_MIME)))
        except ET.ParseError:
            return
        kind = root.get("kind", "events")
        used = proj_sids(self.ctx.proj)
        els = [fresh_sids(copy.deepcopy(e), used) for e in root]
        if not els:
            return
        self.ctx.undo.beginMacro("Paste")
        if kind in ("condition", "action"):
            block = self._current_block()
            if block is None:
                self.ctx.undo.endMacro()
                return
            cont = self._ensure(block, kind + "s")
            rows = [r for r in self.selected_rows() if self.parent_of.get(r) is cont]
            idx = list(cont).index(rows[-1]) + 1 if rows else len(cont)
            for i, e in enumerate(els):
                self.push(InsertElement(self.ctx, self.rel, cont, e, idx + i, "Paste"))
        else:
            parent, idx = self._insert_point()
            for i, e in enumerate(els):
                self.push(InsertElement(self.ctx, self.rel, parent, e, idx + i, "Paste"))
        self.ctx.undo.endMacro()
        self.sel = els
        QTimer.singleShot(0, lambda: self.viewport().update())

    # ---- drag and drop ------------------------------------------------------------------------------
    def _start_drag(self) -> None:
        _pos, h, mods = self._press
        rows = self.selected_rows()
        if h.row is not None and rows:
            self._drag = {"what": "rows", "els": list(rows), "kind": rows[0].tag}
        else:
            nodes = [e for e in self.selected_nodes() if e in self.parent_of]
            if not nodes:
                return
            nodes = [e for e in nodes if not any(self._is_inside(e, o) for o in nodes if o is not e)]
            self._drag = {"what": "nodes", "els": nodes}
        self.viewport().setCursor(Qt.DragMoveCursor)
        self._autoscroll.start()

    def _do_autoscroll(self) -> None:
        if not self._drag:
            self._autoscroll.stop()
            return
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        vh = self.viewport().height()
        vs = self.verticalScrollBar()
        if pos.y() < 30:
            vs.setValue(vs.value() - int((30 - pos.y()) / 2) - 2)
        elif pos.y() > vh - 30:
            vs.setValue(vs.value() + int((pos.y() - vh + 30) / 2) + 2)
        else:
            return
        self._update_drag(QPointF(pos), QApplication.keyboardModifiers())

    def _forbidden(self, n: Node) -> bool:
        """Dropping onto (or into) one of the dragged events or their children."""
        for e in self._drag["els"]:
            if n.el is e or self._is_inside(n.el, e):
                return True
        return False

    def _update_drag(self, pos, mods) -> None:
        d = self._drag
        d["target"] = None
        d["indicator"] = None
        pt = self.to_content(pos)
        h = self.hit(pos)
        W = self.content_width()
        if d["what"] == "rows":
            n = h.node
            if n is None or n.kind != "block":
                self.viewport().update()
                return
            rows = n.conds if d["kind"] == "condition" else n.acts
            col = n.cond_rect if d["kind"] == "condition" else n.act_rect
            idx = len(rows)
            y = rows[-1].rect.bottom() if rows else col.top() + 2
            for i, r in enumerate(rows):
                if pt.y() < r.rect.center().y():
                    idx, y = i, r.rect.top()
                    break
            d["target"] = ("rows", n.el, idx)
            d["indicator"] = (col.left() + 2, y, col.right() - 2)
        else:
            if h.area == "add_event" or (h.node is None and pt.y() > (self.flat[-1].span.bottom() if self.flat else 0)):
                ev = self.sheet.events
                d["target"] = ("into", ev, len(ev))
                y = self.flat[-1].span.bottom() if self.flat else 0
                d["indicator"] = (NUM_W, y + 1, W)
            elif h.node is not None and not self._forbidden(h.node):
                n = h.node
                r = n.rect
                f = (pt.y() - r.top()) / max(1.0, r.height())
                can_into = n.kind in ("block", "group")
                if can_into and 0.3 <= f <= 0.7 or (can_into and f > 0.7 and n.children and not n.collapsed):
                    cont = n.el.find("sub-events")
                    d["target"] = ("into_el", n.el, 0 if f > 0.7 else None)
                    y = r.bottom() if f > 0.7 or not n.children or n.collapsed else n.span.bottom()
                    d["indicator"] = (r.left() + INDENT, y, W)
                elif f < 0.5:
                    d["target"] = ("before", n.el)
                    d["indicator"] = (r.left(), r.top(), W)
                else:
                    d["target"] = ("after", n.el)
                    d["indicator"] = (r.left(), n.span.bottom(), W)
        self.viewport().update()

    def _finish_drag(self, mods) -> None:
        d, self._drag = self._drag, None
        self._autoscroll.stop()
        self.viewport().setCursor(Qt.ArrowCursor)
        t = d.get("target")
        self.viewport().update()
        if not t:
            return
        copy_mode = bool(mods & Qt.ControlModifier)
        used = proj_sids(self.ctx.proj) if copy_mode else None
        els = d["els"]
        self.ctx.undo.beginMacro("Copy" if copy_mode else "Move")
        try:
            if t[0] == "rows":
                block, idx = t[1], t[2]
                cont = self._ensure(block, d["kind"] + "s")
                ref = list(cont)[idx] if idx < len(cont) else None
                moving = []
                for e in els:
                    if copy_mode:
                        moving.append(fresh_sids(copy.deepcopy(e), used))
                    else:
                        if e is ref:   # dropping onto itself
                            ref = next((x for x in list(cont)[list(cont).index(e) + 1:] if x not in els), None)
                        self.push(RemoveElement(self.ctx, self.rel, self.parent_of[e], e, "Move"))
                        moving.append(e)
                pos = list(cont).index(ref) if ref is not None and ref in list(cont) else len(cont)
                for i, e in enumerate(moving):
                    self.push(InsertElement(self.ctx, self.rel, cont, e, pos + i, "Move"))
            else:
                kind = t[0]
                if kind == "into_el":
                    owner = t[1]
                    cont = self._ensure(owner, "sub-events")
                    ref = (list(cont)[0] if len(cont) else None) if t[2] == 0 else None
                elif kind == "into":
                    cont, ref = t[1], None
                else:
                    ref_el = t[1]
                    cont = self.parent_of[ref_el]
                    if kind == "before":
                        ref = ref_el
                    else:
                        sib = list(cont)
                        i = sib.index(ref_el) + 1
                        while i < len(sib) and sib[i] in els:
                            i += 1
                        ref = sib[i] if i < len(sib) else None
                moving = []
                for e in els:
                    if copy_mode:
                        moving.append(fresh_sids(copy.deepcopy(e), used))
                    else:
                        if e is ref:
                            sib = list(cont)
                            i = sib.index(e) + 1
                            while i < len(sib) and sib[i] in els:
                                i += 1
                            ref = sib[i] if i < len(sib) else None
                        self.push(RemoveElement(self.ctx, self.rel, self.parent_of[e], e, "Move"))
                        moving.append(e)
                pos = list(cont).index(ref) if ref is not None and ref in list(cont) else len(cont)
                for i, e in enumerate(moving):
                    self.push(InsertElement(self.ctx, self.rel, cont, e, pos + i, "Move"))
                if kind == "into_el":
                    n = self.node_of(t[1])
                    if n is not None and n.collapsed:
                        self.toggle_collapse(n)
        finally:
            self.ctx.undo.endMacro()
        self.sel = moving

    # ---- context menu ----------------------------------------------------------------------------
    def _menu(self, pos) -> None:
        h = self.hit(pos)
        m = QMenu(self)
        rows = self.selected_rows()
        block = self._current_block()
        nodes = self.selected_nodes()

        def act(text, fn, key=None, enabled=True):
            a = m.addAction(text + (f"\t{key}" if key else ""), fn)
            a.setEnabled(enabled)
            return a
        if rows:
            act("Edit…", lambda: self.edit_row(rows[0]), "Enter", len(rows) == 1)
            if rows[0].tag == "condition":
                act("Invert", self.invert_selected, "I")
            act("Replace object…", self.replace_object, "R")
            act("Toggle disabled", self.toggle_disabled, "D")
            m.addSeparator()
        act("Add event", lambda: self.add_event(), "E")
        act("Add sub-event", self.add_sub_event, "S", bool(block is not None or (nodes and nodes[-1].tag == "event-group")))
        act("Add condition", lambda: self.add_condition(), "C", block is not None)
        act("Add action", lambda: self.add_action(), "A", block is not None)
        act("Add comment", self.add_comment, "Q")
        act("Add group", self.add_group, "G")
        act("Add variable", self.add_variable, "V")
        if nodes:
            m.addSeparator()
            el = nodes[0]
            if el.tag == "event-block":
                act("Make 'or' block" if el.get("any") != "1" else "Make 'and' block", self.toggle_or, "Y")
                act("Toggle disabled", self.toggle_disabled, "D")
            elif el.tag == "event-group":
                act("Edit group…", lambda: self.edit_group(el))
                act("Activate" if el.get("inactive") == "1" else "Deactivate",
                    lambda: self.push(SetAttr(self.ctx, self.rel, el, "inactive",
                                              None if el.get("inactive") == "1" else "1", "Group active")))
            elif el.tag == "comment":
                act("Edit comment…", lambda: self.edit_comment(el))
            elif el.tag == "variable":
                act("Edit variable…", lambda: self.edit_variable(el))
        m.addSeparator()
        act("Cut", self.cut, "Ctrl+X", bool(self.sel))
        act("Copy", self.copy, "Ctrl+C", bool(self.sel))
        md = QApplication.clipboard().mimeData()
        act("Paste", self.paste, "Ctrl+V", bool(md and md.hasFormat(CLIP_MIME)))
        act("Delete", self.delete_selected, "Del", bool(self.sel))
        m.addSeparator()
        act("Collapse all", self.collapse_all)
        act("Expand all", self.expand_all)
        m.exec(self.viewport().mapToGlobal(pos))

    # ---- text dump (tests, accessibility) -------------------------------------------------------------
    def dump(self) -> str:
        out = []

        def walk(nodes, depth):
            for n in nodes:
                ind = "  " * depth
                if n.kind == "block":
                    j = " — or — " if n.el.get("any") == "1" else " ; "
                    c = j.join(self.idx.text(r.el) for r in n.conds)
                    a = " ; ".join(self.idx.text(r.el) for r in n.acts)
                    out.append(f"{ind}{n.number}. {c} | {a}")
                elif n.kind == "group":
                    desc = n.el.get("description", "")
                    out.append(f"{ind}Group: {n.el.get('title', '')}" + (f" — {desc}" if desc else ""))
                elif n.kind == "comment":
                    out.append(f"{ind}// {n.el.text or ''}")
                elif n.kind == "variable":
                    el = n.el
                    kind = "Constant" if el.get("constant") == "1" else (
                        "Static" if el.get("static") == "1" else ("Global" if n.depth == 0 else "Local"))
                    val = f'"{el.text or ""}"' if el.get("type") == "text" else (el.text or "")
                    out.append(f"{ind}{kind} {el.get('type', 'number')} {el.get('name', '')} = {val}")
                elif n.kind == "include":
                    out.append(f"{ind}Include event sheet ‘{n.el.text or ''}’")
                walk(n.children, depth + 1)
        walk(self.roots, 0)
        return "\n".join(out)


def _at(p: QPainter, x: float, y: float) -> QPainter:
    p.save()
    p.translate(x, y)
    return p
