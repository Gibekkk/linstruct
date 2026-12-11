"""Properties bar: typed editors for the selected thing, like Construct 2's.

Rows are built from the plugin's / behavior's own property list (drop-downs for combos, colour
and font pickers, checkboxes) and carry the action that commits a new value as one undo step.
Selections are kept as keys (names, uids) so the bar survives structural edits and undo."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from PySide6.QtCore import QModelIndex, Qt, QTimer
from PySide6.QtGui import QColor, QDoubleValidator, QFont, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QColorDialog, QComboBox, QFontDialog, QLineEdit,
                               QStyledItemDelegate, QTreeWidget, QTreeWidgetItem)

from ..build.compiler import BLEND, tag_of
from ..model import edit as E
from ..model.c2 import EventSheet, Family, Instance, Layout, ObjectType, fmt_num
from ..model.xmlio import child_text
from .context import Context, SetText

ROLE = Qt.UserRole


@dataclass
class LayerRef:
    """A layer of a layout, as a Properties bar target."""
    rel: str
    name: str


@dataclass
class Row:
    label: str
    value: str = ""
    kind: str = "ro"        # ro, text, number, int, combo, bool, color, font, link
    options: list = field(default_factory=list)
    commit: object = None   # callable(new value as text)
    action: object = None   # callable() for links
    tip: str = ""
    on_off: tuple = ("1", "0")   # bool: (true text, false text)


class Delegate(QStyledItemDelegate):
    def __init__(self, view: "PropertiesView"):
        super().__init__(view)
        self.view = view

    def createEditor(self, parent, option, index: QModelIndex):
        row = self.view.row_at(index)
        if row is None or index.column() != 1:
            return None
        if row.kind == "combo":
            w = QComboBox(parent)
            w.addItems(row.options)
            w.activated.connect(lambda _i, w=w: self.commitData.emit(w) or self.closeEditor.emit(w))
            return w
        if row.kind in ("text", "number", "int"):
            w = QLineEdit(parent)
            if row.kind != "text":
                v = QDoubleValidator(w)
                v.setNotation(QDoubleValidator.StandardNotation)
                w.setValidator(v)
            return w
        return None

    def setEditorData(self, editor, index) -> None:
        row = self.view.row_at(index)
        if isinstance(editor, QComboBox):
            i = editor.findText(row.value)
            editor.setCurrentIndex(max(0, i))
            QTimer.singleShot(0, editor.showPopup)
        elif isinstance(editor, QLineEdit):
            editor.setText(row.value)
            editor.selectAll()

    def setModelData(self, editor, model, index) -> None:
        row = self.view.row_at(index)
        if row is None:
            return
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        if row.kind in ("number", "int"):
            try:
                f = float(value.replace(",", "."))
            except ValueError:
                return
            value = str(int(round(f))) if row.kind == "int" else fmt_num(f)
        if value != row.value and row.commit is not None:
            self.view.commit(row, value)


def font_text(spec: str) -> str:
    parts = [p.strip() for p in spec.split(",")]
    try:
        size = float(parts[1])
        size_s = f"{-size:g}px" if size < 0 else f"{size:g}pt"
    except (IndexError, ValueError):
        size_s = ""
    style = []
    if len(parts) > 2 and parts[2].isdigit() and int(parts[2]) >= 700:
        style.append("bold")
    if len(parts) > 3 and parts[3] not in ("", "0"):
        style.append("italic")
    return " ".join([parts[0], size_s] + style)


def font_spec(f: QFont) -> str:
    px = f.pixelSize() if f.pixelSize() > 0 else round(f.pointSizeF() * 4 / 3)
    w = 700 if f.bold() else 400
    return f"{f.family()},-{px},{w},{1 if f.italic() else 0}"


def parse_rgb(s: str) -> QColor:
    try:
        r, g, b = (int(float(x)) for x in s.split(",")[:3])
        return QColor(r, g, b)
    except ValueError:
        return QColor(0, 0, 0)


class PropertiesView(QTreeWidget):
    def __init__(self, ctx: Context, actions=None):
        super().__init__()
        self.ctx = ctx
        self.actions = actions          # ui.actions.Actions (dialogs, renames, ...)
        self.open_animations = None     # callable(type name), set by the main window
        self.key = None                 # what is shown, as ("kind", ...) — see _resolve
        self.rows: list[Row] = []
        self.setColumnCount(2)
        self.setHeaderLabels(["Property", "Value"])
        self.setAlternatingRowColors(True)
        self.setRootIsDecorated(False)
        self.setIndentation(8)
        self.header().resizeSection(0, 150)
        self.setItemDelegate(Delegate(self))
        self.setEditTriggers(QAbstractItemView.CurrentChanged | QAbstractItemView.SelectedClicked
                             | QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.itemChanged.connect(self._item_changed)
        self.itemClicked.connect(self._clicked)
        ctx.changed.connect(self._schedule_refresh)
        ctx.renamed.connect(self._renamed)
        self._building = False
        self._pending = False

    # ---- target handling ----
    def show_target(self, target) -> None:
        self.key = self._key_of(target)
        self._refresh()

    @staticmethod
    def _key_of(t):
        if isinstance(t, Instance):
            return ("inst", t.layout.rel, t.uid)
        if isinstance(t, list):
            return ("insts", t[0].layout.rel, tuple(i.uid for i in t)) if t else None
        if isinstance(t, ObjectType):
            return ("type", t.name)
        if isinstance(t, Family):
            return ("type", t.name)
        if isinstance(t, Layout):
            return ("layout", t.rel)
        if isinstance(t, EventSheet):
            return ("sheet", t.rel)
        if isinstance(t, LayerRef):
            return ("layer", t.rel, t.name)
        if t == "project":
            return ("project",)
        return None

    @property
    def target(self):
        return self._resolve()

    def _resolve(self):
        c2, k = self.ctx.c2, self.key
        if c2 is None or k is None:
            return None
        proj = self.ctx.proj
        if k[0] in ("inst", "insts", "layout", "layer") and k[1] not in proj.files:
            return None
        if k[0] == "inst":
            lay = Layout(proj, k[1])
            return next((i for i in lay.all_instances() if i.uid == k[2]), None)
        if k[0] == "insts":
            lay = Layout(proj, k[1])
            insts = [i for i in lay.all_instances() if i.uid in k[2]]
            return insts or None
        if k[0] == "type":
            return c2.object_type(k[1]) or c2.family(k[1])
        if k[0] == "layout":
            return Layout(proj, k[1])
        if k[0] == "sheet":
            return EventSheet(proj, k[1]) if k[1] in proj.files else None
        if k[0] == "layer":
            return LayerRef(k[1], k[2]) if any(l.name == k[2] for l in Layout(proj, k[1]).layers()) else None
        if k[0] == "project":
            return "project"
        return None

    def _renamed(self, old: str, new: str) -> None:
        if self.key and len(self.key) > 1 and self.key[1] == old:
            self.key = (self.key[0], new) + tuple(self.key[2:])

    def _schedule_refresh(self, _rel: str = "") -> None:
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._refresh)

    def _refresh(self) -> None:
        self._pending = False
        import shiboken6
        if not shiboken6.isValid(self):
            return
        cur = self.currentItem().text(0) if self.currentItem() else None
        sb = self.verticalScrollBar().value()
        self._building = True
        self.clear()
        self.rows = []
        try:
            t = self._resolve()
            if isinstance(t, Instance):
                self._instance(t)
            elif isinstance(t, list):
                self._instances(t)
            elif isinstance(t, ObjectType):
                self._objtype(t)
            elif isinstance(t, Family):
                self._family(t)
            elif isinstance(t, Layout):
                self._layout(t)
            elif isinstance(t, EventSheet):
                self._sheet(t)
            elif isinstance(t, LayerRef):
                self._layer(t)
            elif t == "project":
                self._project()
        finally:
            self._building = False
        self.expandAll()
        self.verticalScrollBar().setValue(sb)
        if cur:
            m = self.findItems(cur, Qt.MatchExactly | Qt.MatchRecursive, 0)
            if m:
                self.blockSignals(True)
                self.setCurrentItem(m[0], 0)
                self.blockSignals(False)

    # ---- rows ----
    def row_at(self, index: QModelIndex) -> Row | None:
        it = self.itemFromIndex(index)
        if it is None:
            return None
        i = it.data(1, ROLE)
        return self.rows[i] if isinstance(i, int) and 0 <= i < len(self.rows) else None

    def _group(self, title: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem([title])
        f = it.font(0)
        f.setBold(True)
        it.setFont(0, f)
        it.setFlags(Qt.ItemIsEnabled)
        it.setBackground(0, self.palette().brush(QPalette.Button))
        it.setForeground(0, self.palette().brush(QPalette.ButtonText))
        self.addTopLevelItem(it)
        it.setFirstColumnSpanned(True)      # only takes effect once the item is in the tree
        return it

    def _add(self, group: QTreeWidgetItem, row: Row) -> QTreeWidgetItem:
        self.rows.append(row)
        it = QTreeWidgetItem([row.label, row.value])
        it.setData(1, ROLE, len(self.rows) - 1)
        it.setToolTip(0, row.tip or row.label)
        it.setToolTip(1, row.tip or row.value)
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        editable = row.commit is not None
        if row.kind == "bool":
            it.setText(1, "")
            flags |= Qt.ItemIsUserCheckable if editable else Qt.NoItemFlags
            it.setCheckState(1, Qt.Checked if row.value == row.on_off[0] else Qt.Unchecked)
        elif row.kind in ("text", "number", "int", "combo") and editable:
            flags |= Qt.ItemIsEditable
        elif row.kind == "color":
            pm = QPixmap(14, 14)
            pm.fill(parse_rgb(row.value))
            it.setIcon(1, QIcon(pm))
        elif row.kind == "font":
            it.setText(1, font_text(row.value))
        elif row.kind == "link":
            f = it.font(1)
            f.setUnderline(True)
            it.setFont(1, f)
            it.setForeground(1, self.palette().brush(QPalette.Link))
        if not editable and row.kind not in ("link",):
            it.setForeground(1, self.palette().brush(QPalette.Disabled, QPalette.Text))
        it.setFlags(flags)
        group.addChild(it)
        return it

    def commit(self, row: Row, value: str) -> None:
        row.commit(value)
        self._schedule_refresh()

    def _item_changed(self, it: QTreeWidgetItem, col: int) -> None:
        if self._building or col != 1:
            return
        i = it.data(1, ROLE)
        row = self.rows[i] if isinstance(i, int) and 0 <= i < len(self.rows) else None
        if row is None or row.kind != "bool" or row.commit is None:
            return
        v = row.on_off[0] if it.checkState(1) == Qt.Checked else row.on_off[1]
        if v != row.value:
            QTimer.singleShot(0, lambda: self.commit(row, v))

    def _clicked(self, it: QTreeWidgetItem, col: int) -> None:
        i = it.data(1, ROLE)
        row = self.rows[i] if isinstance(i, int) and 0 <= i < len(self.rows) else None
        if row is None:
            return
        if row.kind == "link" and row.action is not None:
            QTimer.singleShot(0, row.action)
        elif row.kind == "color" and row.commit is not None:
            c = QColorDialog.getColor(parse_rgb(row.value), self, row.label)
            if c.isValid():
                self.commit(row, f"{c.red()},{c.green()},{c.blue()}")
        elif row.kind == "font" and row.commit is not None:
            from .layout_view import parse_c2_font
            ok, f = QFontDialog.getFont(parse_c2_font(row.value), self, row.label)
            if isinstance(ok, QFont):          # PySide returns (bool, QFont) or (QFont, bool)
                ok, f = f, ok
            if ok:
                self.commit(row, font_spec(f))

    # ---- commit helpers ----
    def _set(self, rel: str, parent, tag: str | None, label: str):
        def fn(v: str) -> None:
            self.ctx.undo.push(SetText(self.ctx, rel, parent, tag, v, f"Set {label}"))
        return fn

    def _set_many(self, targets, label: str):
        """targets: [(rel, parent, tag)] set to the same value as one undo step."""
        def fn(v: str) -> None:
            self.ctx.undo.beginMacro(f"Set {label}")
            for rel, parent, tag in targets:
                self.ctx.undo.push(SetText(self.ctx, rel, parent, tag, v, f"Set {label}"))
            self.ctx.undo.endMacro()
        return fn

    def _edit(self, label: str, fn):
        if self.actions is not None:
            return self.actions._edit(label, fn)
        from .editors import do_edit
        return do_edit(self.ctx, self, label, fn)

    def _link(self, g, label: str, text: str, action) -> None:
        self._add(g, Row(label, text, "link", action=action))

    def _typed(self, rel: str, parent, prop, label: str | None = None, value: str | None = None,
               setter=None) -> Row:
        """A row for an edittime property (Prop) stored as child <tag_of(name)> of `parent`."""
        tag = tag_of(prop.name)
        cur = child_text(parent, tag, "") if value is None else value
        if parent.find(tag) is None and value is None:
            cur = E.default_prop_xml(prop, E.install_of(self.ctx.catalog)) or ""
        commit = setter or self._set(rel, parent, tag, prop.name)
        k = prop.kind
        if k == "ept_combo":
            return Row(label or prop.name, cur, "combo", list(prop.options), commit)
        if k == "ept_color":
            return Row(label or prop.name, cur, "color", commit=commit)
        if k == "ept_font":
            return Row(label or prop.name, cur, "font", commit=commit)
        if k == "ept_integer":
            return Row(label or prop.name, cur, "int", commit=commit)
        if k == "ept_float":
            return Row(label or prop.name, cur, "number", commit=commit)
        return Row(label or prop.name, cur, "text", commit=commit)

    # ---- instances ----
    def _instance(self, inst: Instance) -> None:
        c2, cat = self.ctx.c2, self.ctx.catalog
        rel = inst.layout.rel
        ot = c2.object_type(inst.type)
        pid = ot.plugin if ot else ""
        g = self._group("Instance")
        self._add(g, Row("Object type", inst.type, "ro"))
        self._add(g, Row("UID", str(inst.uid), "ro"))
        layers = inst.layout.layers()
        mine = next((l.name for l in layers for i in l.instances() if i.uid == inst.uid), None)
        if mine is not None and self.actions is not None:
            self._add(g, Row("Layer", mine, "combo", [l.name for l in layers],
                             lambda v: self.actions.move_to_layer(inst.layout.name, [inst.uid], v)))
        w = inst.el.find("world")
        if w is not None:
            g = self._group("Common")
            self._world_rows(g, [(rel, w)])
        props = inst.el.find("properties")
        defs = E.addon_props(cat, "plugin", pid)
        if defs or (props is not None and len(props)):
            pa = cat.plugins.get(pid) if cat else None
            g = self._group(f"{pa.settings.get('name', pid) if pa else (pid or 'Object')} properties")
            self._plugin_rows(g, inst, rel, props, defs, pid)
        self._instance_variable_rows(inst, rel)
        self._behavior_rows(inst, rel)
        self._effect_rows(inst, rel)
        if ot is not None:
            self._objtype_rows(ot, "Object type properties")

    def _world_rows(self, g, worlds) -> None:
        """worlds: [(rel, <world>)] — one or many instances."""
        rel0, w0 = worlds[0]
        many = len(worlds) > 1

        def setter(tag, label, conv=None):
            targets = [(r, w, tag) for r, w in worlds]

            def fn(v: str) -> None:
                if conv is not None:
                    v = conv(v)
                self._set_many(targets, label)(v)
            return fn
        for tag, label in (("x", "X"), ("y", "Y"), ("width", "Width"), ("height", "Height")):
            if w0.find(tag) is not None:
                self._add(g, Row(label, "" if many and len({child_text(w, tag) for _, w in worlds}) > 1
                                 else child_text(w0, tag), "number", commit=setter(tag, label)))
        if w0.find("angle") is not None:
            deg = fmt_num(round(math.degrees(float(child_text(w0, "angle", "0") or 0)), 4))
            self._add(g, Row("Angle", deg, "number", tip="Degrees",
                             commit=setter("angle", "angle", lambda v: fmt_num(round(math.radians(float(v)), 12)))))
        if w0.find("opacity") is not None:
            pct = fmt_num(round(float(child_text(w0, "opacity", "1") or 1) * 100, 4))
            self._add(g, Row("Opacity", pct, "number", tip="Percent (0-100)",
                             commit=setter("opacity", "opacity", lambda v: fmt_num(max(0.0, min(1.0, float(v) / 100))))))
        if w0.find("z") is not None and child_text(w0, "z", "0") not in ("", "0"):
            self._add(g, Row("Z elevation", child_text(w0, "z"), "number", commit=setter("z", "Z elevation")))

    def _plugin_rows(self, g, inst: Instance, rel: str, props, defs, pid: str) -> None:
        import xml.etree.ElementTree as ET
        from .context import InsertElement
        missing = props is None
        if missing:                       # created (as an undoable step) on the first edit
            props = ET.Element("properties")
        known = set()

        def setter_for(tag: str, label: str):
            if not missing:
                return None

            def fn(v: str) -> None:
                self.ctx.undo.beginMacro(f"Set {label}")
                if props not in list(inst.el):
                    self.ctx.undo.push(InsertElement(self.ctx, rel, inst.el, props, 0))
                self.ctx.undo.push(SetText(self.ctx, rel, props, tag, v))
                self.ctx.undo.endMacro()
            return fn
        for p in defs:
            if p.kind == "ept_section":
                continue
            if p.kind == "ept_link":
                act = self._plugin_link(inst, p.name, pid)
                if act is not None:
                    self._link(g, p.name, act[0], act[1])
                continue
            known.add(tag_of(p.name))
            r = self._typed(rel, props, p, setter=setter_for(tag_of(p.name), p.name))
            if p.name == "Initial animation":
                ot = self.ctx.c2.object_type(inst.type)
                if ot is not None and ot.animations():
                    r.kind, r.options = "combo", [a.name for a in ot.animations()]
            self._add(g, r)
        for p in props:                 # values the plugin definition doesn't list (or no C2 install)
            if p.tag in known:
                continue
            if p.tag in ("effect", "blend-mode"):
                continue
            self._add(g, Row(p.tag.replace("-", " ").capitalize(), p.text or "", "text",
                             commit=self._set(rel, props, p.tag, p.tag)))
        bm = inst.el.find("blend-mode")
        if bm is not None:
            idx = int(float(bm.text or 0)) if (bm.text or "0").replace(".", "").isdigit() else 0
            opts = [b.capitalize() for b in BLEND]
            self._add(g, Row("Blend mode", opts[min(idx, len(opts) - 1)], "combo", opts,
                             lambda v: self._set(rel, inst.el, "blend-mode", "blend mode")(str(opts.index(v)))))

    def _plugin_link(self, inst: Instance, name: str, pid: str):
        a = self.actions
        if a is None:
            return None
        t = inst.type
        if name == "Animations":
            return "Edit", lambda: a.edit_animations(t)
        if name == "Image":
            return "Edit", lambda: a.edit_texture(t)
        if name == "Size":
            return "Make 1:1", lambda: self._make_original_size(inst.layout.rel, inst.uid)
        return None

    def _make_original_size(self, rel: str, uid: int) -> None:
        from .layout_view import instance_image_rel
        lay = Layout(self.ctx.proj, rel)
        inst = next((i for i in lay.all_instances() if i.uid == uid), None)
        if inst is None:
            return
        img_rel, _ = instance_image_rel(self.ctx, inst)
        data = self.ctx.proj.files.get(img_rel) if img_rel else None
        w, h = E.png_size(data) if data else (0, 0)
        if w and h:
            wel = inst.el.find("world")
            self.ctx.undo.beginMacro("Make 1:1")
            self.ctx.undo.push(SetText(self.ctx, rel, wel, "width", fmt_num(w)))
            self.ctx.undo.push(SetText(self.ctx, rel, wel, "height", fmt_num(h)))
            self.ctx.undo.endMacro()

    def _var_defs(self, type_name: str) -> dict[str, str]:
        out = {}
        t = E.type_el(self.ctx.c2, type_name)
        if t is None:
            return out
        for o in E.families_of(self.ctx.c2, type_name) + [t]:
            for v in o.iter("instance-variable"):
                out[v.get("name", "")] = v.get("type", "number")
        return out

    def _instance_variable_rows(self, inst: Instance, rel: str) -> None:
        ivs = inst.el.find("instance-variables")
        defs = self._var_defs(inst.type)
        if not defs and (ivs is None or not len(ivs)):
            if self.actions is not None:
                g = self._group("Instance variables")
                self._link(g, "Instance variables", "Add / edit", lambda: self.actions.edit_variables(inst.type))
            return
        g = self._group("Instance variables")
        for v in (ivs if ivs is not None else []):
            vt = defs.get(v.tag, "string")
            com = self._set(rel, ivs, v.tag, v.tag)
            if vt == "boolean":
                self._add(g, Row(v.tag, v.text or "false", "combo", ["false", "true"], com))
            else:
                self._add(g, Row(v.tag, v.text or "", "number" if vt == "number" else "text", commit=com))
        if self.actions is not None:
            self._link(g, "Instance variables", "Add / edit", lambda: self.actions.edit_variables(inst.type))

    def _behavior_ids(self, type_name: str) -> dict[str, str]:
        out = {}
        t = E.type_el(self.ctx.c2, type_name)
        if t is None:
            return out
        for o in E.families_of(self.ctx.c2, type_name) + [t]:
            for bt in o.iter("behavior-type"):
                b = bt.find("behavior")
                out[bt.get("name", "")] = b.get("id", "") if b is not None else ""
        return out

    def _behavior_rows(self, inst: Instance, rel: str) -> None:
        bi = inst.el.find("behavior-instances")
        ids = self._behavior_ids(inst.type)
        if (bi is None or not len(bi)) and not ids:
            if self.actions is not None:
                g = self._group("Behaviors")
                self._link(g, "Behaviors", "Add / edit", lambda: self.actions.edit_behaviors(inst.type))
            return
        for b in (bi if bi is not None else []):
            name = b.get("type", "")
            g = self._group(f"Behavior: {name}")
            bp = b.find("properties")
            if bp is None:
                continue
            defs = [p for p in E.addon_props(self.ctx.catalog, "behavior", ids.get(name, ""))
                    if p.kind not in ("ept_link", "ept_section")]
            known = set()
            for p in defs:
                known.add(tag_of(p.name))
                self._add(g, self._typed(rel, bp, p))
            for p in bp:
                if p.tag not in known:
                    self._add(g, Row(p.tag.replace("-", " ").capitalize(), p.text or "", "text",
                                     commit=self._set(rel, bp, p.tag, f"{name} {p.tag}")))
        if self.actions is not None:
            g = self._group("Behaviors")
            self._link(g, "Behaviors", "Add / edit", lambda: self.actions.edit_behaviors(inst.type))

    FALLBACKS = ["Normal", "Additive", "XOR", "Copy", "Destination over", "Source in", "Destination in",
                 "Source out", "Destination out", "Source atop", "Destination atop", "Destroy"]

    def _effect_rows(self, inst: Instance, rel: str) -> None:
        c2 = self.ctx.c2
        owners = [f.get("name", "") for f in E.families_of(c2, inst.type)] + [inst.type]
        if not any(E.effect_names(c2, o) for o in owners) and inst.el.find("effect-fallback") is None:
            return
        g = self._group("Effects")
        for o in owners:
            self._fx_param_rows(g, o, inst.uid, inherited=o != inst.type)
        self._fallback_row(g, rel, inst.el)
        if self.actions is not None:
            self._link(g, "Effects", "Add / edit", lambda: self.actions.edit_effects(inst.type))

    def _fx_param_rows(self, g, owner, uid=None, inherited: bool = False) -> None:
        """One row per effect, then its parameters (editable; percent shown as 0-100)."""
        c2, cat = self.ctx.c2, self.ctx.catalog
        effects = getattr(cat, "effects", {}) or {}
        for name in E.effect_names(c2, owner):
            eid = E.effect_id(c2, owner, name)
            d = effects.get(eid)
            self._add(g, Row(name, (d.name if d else eid) + (f" (from {owner})" if inherited else ""), "ro",
                             tip=(d.desc if d else "This effect isn't in your Construct 2 folder (effects/)")))
            try:
                params = E.effect_params(c2, cat, owner, name, uid)
            except E.EditError:
                params = []
            for uniform, pname, ptype, value, desc in params:
                pct = ptype == "percent"

                def commit(v, uniform=uniform, pct=pct, name=name):
                    val = float(v) / 100 if pct else float(v)
                    self._edit("Set effect parameter",
                               lambda: E.set_effect_param(self.ctx.c2, self.ctx.catalog, owner, name, uniform, val, uid))
                self._add(g, Row(f"    {pname}", fmt_num(round(value * 100, 4) if pct else value), "number",
                                 commit=commit, tip=(desc + (" (percent)" if pct else "")).strip()))

    def _fallback_row(self, g, rel: str, el) -> None:
        fb = el.find("effect-fallback")
        if fb is None:
            return
        opts = self.FALLBACKS
        try:
            i = int(float(fb.text or 0))
        except ValueError:
            i = 0
        i = i if 0 <= i < len(opts) else 0
        self._add(g, Row("Fallback", opts[i], "combo", opts,
                         lambda v: self._set(rel, el, "effect-fallback", "effect fallback")(str(opts.index(v))),
                         tip="Blend mode used when WebGL (and so the effects) isn't available"))

    def _instances(self, insts: list[Instance]) -> None:
        g = self._group(f"{len(insts)} instances selected")
        types = sorted({i.type for i in insts})
        self._add(g, Row("Object types", ", ".join(types), "ro"))
        worlds = [(i.layout.rel, i.el.find("world")) for i in insts if i.el.find("world") is not None]
        if worlds:
            g = self._group("Common")
            self._world_rows(g, worlds)
        if self.actions is not None:
            lay = insts[0].layout
            g = self._group("Layer")
            self._add(g, Row("Move to layer", "", "combo", [l.name for l in lay.layers()],
                             lambda v: self.actions.move_to_layer(lay.name, [i.uid for i in insts], v)))

    # ---- object types and families ----
    def _objtype(self, ot: ObjectType) -> None:
        self._objtype_rows(ot, "Object type")

    def _objtype_rows(self, ot: ObjectType, title: str) -> None:
        a = self.actions
        g = self._group(title)
        name = ot.name
        self._add(g, Row("Name", name, "text", commit=(lambda v: self._rename_type(name, v)) if a else None))
        cat = self.ctx.catalog
        pa = cat.plugins.get(ot.plugin) if cat else None
        self._add(g, Row("Plugin", pa.settings.get("name", ot.plugin) if pa else ot.plugin, "ro",
                         tip=pa.settings.get("description", "") if pa else ""))
        self._add(g, Row("Global", "1" if ot.is_global else "0", "bool",
                         commit=(lambda v: a.set_global(name, v == "1")) if a else None,
                         tip="Global objects are not destroyed when the layout changes"))
        if a is None:
            return
        n_vars = len(ot.instance_variables())
        n_beh = len(ot.behaviors())
        self._link(g, "Instance variables", f"Add / edit ({n_vars})", lambda: a.edit_variables(name))
        self._link(g, "Behaviors", f"Add / edit ({n_beh})", lambda: a.edit_behaviors(name))
        n_fx = len(E.effect_names(self.ctx.c2, name))
        self._link(g, "Effects", f"Add / edit ({n_fx})", lambda: a.edit_effects(name))
        cont = E.container_of(self.ctx.c2, name)
        self._link(g, "Container", ", ".join(c for c in cont if c != name) or "Add / edit", lambda: a.edit_container(name))
        if ot.animations():
            self._link(g, "Animations", f"Edit ({len(ot.animations())})", lambda: a.edit_animations(name))
        elif ot.el.find("texture") is not None:
            self._link(g, "Image", "Edit…", lambda: a.edit_texture(name))
            self._link(g, "", "Replace from file…", lambda: a.replace_texture(name))
            self._link(g, "", "Edit in external editor", lambda: a.edit_texture_externally(name))
        fams = [f.name for f in self.ctx.c2.families() if name in f.members]
        self._add(g, Row("Families", ", ".join(fams) or "(none)", "ro"))
        self._link(g, "", "Add to a new family…", lambda: a.new_family([name]))

    def _rename_type(self, old: str, new: str) -> None:
        if self._edit(f"Rename {old}", lambda: E.rename_object(self.ctx.c2, self.ctx.catalog, old, new) or True):
            if self.key and self.key[0] == "type" and self.key[1] == old:
                self.key = ("type", new)

    def _family(self, fam: Family) -> None:
        a = self.actions
        name = fam.name
        g = self._group("Family")
        self._add(g, Row("Name", name, "text", commit=(lambda v: self._rename_type(name, v)) if a else None))
        self._add(g, Row("Plugin", fam.plugin, "ro"))
        self._add(g, Row("Members", ", ".join(fam.members), "ro"))
        if a is None:
            return
        self._link(g, "", "Edit members…", lambda: a.edit_family(name))
        nv = len(list(fam.el.iter("instance-variable")))
        nb = len(list(fam.el.iter("behavior-type")))
        self._link(g, "Instance variables", f"Add / edit ({nv})", lambda: a.edit_variables(name))
        self._link(g, "Behaviors", f"Add / edit ({nb})", lambda: a.edit_behaviors(name))
        self._link(g, "Effects", f"Add / edit ({len(E.effect_names(self.ctx.c2, name))})", lambda: a.edit_effects(name))

    # ---- layouts, layers, event sheets ----
    def _layout(self, lay: Layout) -> None:
        a = self.actions
        rel, el = lay.rel, lay.el
        name = lay.name
        g = self._group("Layout properties")
        self._add(g, Row("Name", name, "text", commit=(lambda v: self._edit(
            "Rename layout", lambda: E.rename_layout(self.ctx.c2, self.ctx.catalog, name, v))) if a else None))
        sheets = ["(none)"] + [e.name for e in self.ctx.c2.event_sheets()]
        self._add(g, Row("Event sheet", lay.event_sheet or "(none)", "combo", sheets,
                         lambda v: self._set(rel, el, "event-sheet", "event sheet")("" if v == "(none)" else v)))
        if el.find("unbounded-scrolling") is not None:
            self._add(g, Row("Unbounded scrolling", child_text(el, "unbounded-scrolling", "0"), "bool",
                             commit=self._set(rel, el, "unbounded-scrolling", "unbounded scrolling")))
        s = el.find("size")
        if s is not None:
            self._add(g, Row("Layout width", child_text(s, "width"), "number", commit=self._set(rel, s, "width", "width")))
            self._add(g, Row("Layout height", child_text(s, "height"), "number", commit=self._set(rel, s, "height", "height")))
        m = el.find("margins")
        if m is not None:
            self._add(g, Row("Margin X", child_text(m, "horizontal"), "number", commit=self._set(rel, m, "horizontal", "margin")))
            self._add(g, Row("Margin Y", child_text(m, "vertical"), "number", commit=self._set(rel, m, "vertical", "margin")))
        g = self._group("Effects")
        self._fx_param_rows(g, ("layout", name))
        if a is not None:
            self._link(g, "Effects", f"Add / edit ({len(E.effect_names(self.ctx.c2, ('layout', name)))})",
                       lambda: a.edit_effects(("layout", name)))
        g = self._group("Layers")
        for l in reversed(lay.layers()):
            ln = l.name
            self._link(g, ln, f"{len(l.instances())} instance(s)" + ("" if l.visible else ", hidden"),
                       lambda ln=ln: self.show_target(LayerRef(rel, ln)))
        if a is not None:
            self._link(g, "", "Add layer…", lambda: a.add_layer(name))
        nw = el.find("nonworld-instances")
        if nw is not None and len(nw):
            g = self._group("Non-world objects")
            for i in nw:
                self._add(g, Row(i.get("type", ""), f"UID {i.get('uid', '')}", "ro"))

    def _layer(self, ref: LayerRef) -> None:
        lay = Layout(self.ctx.proj, ref.rel)
        layer = next((l for l in lay.layers() if l.name == ref.name), None)
        if layer is None:
            return
        el, rel = layer.el, ref.rel
        a = self.actions
        lname, layname = layer.name, lay.name
        g = self._group(f"Layer properties ({layname})")

        def rename(v):
            if self._edit("Rename layer", lambda: E.rename_layer(self.ctx.c2, layname, lname, v) or True):
                self.key = ("layer", rel, v)
        self._add(g, Row("Name", lname, "text", commit=rename if a else None))
        self._add(g, Row("Initially visible", child_text(el, "initially-visible", "1"), "bool",
                         commit=self._set(rel, el, "initially-visible", "initially visible")))
        self._add(g, Row("Background color", child_text(el, "background-color", "255,255,255"), "color",
                         commit=self._set(rel, el, "background-color", "background color")))
        self._add(g, Row("Transparent", child_text(el, "transparent", "0"), "bool",
                         commit=self._set(rel, el, "transparent", "transparent")))
        pct = lambda tag, d="1": fmt_num(round(float(child_text(el, tag, d) or d) * 100, 4))
        to01 = lambda setter: (lambda v: setter(fmt_num(float(v) / 100)))
        self._add(g, Row("Opacity", pct("opacity"), "number", tip="Percent",
                         commit=to01(self._set(rel, el, "opacity", "opacity"))))
        self._add(g, Row("Force own texture", child_text(el, "force-own-texture", "0"), "bool",
                         commit=self._set(rel, el, "force-own-texture", "force own texture")))
        self._add(g, Row("Scale rate", pct("zoom-rate"), "number", tip="Percent",
                         commit=to01(self._set(rel, el, "zoom-rate", "scale rate"))))
        px = el.find("parallax")
        if px is not None:
            for tag, label in (("x", "Parallax X"), ("y", "Parallax Y")):
                self._add(g, Row(label, fmt_num(round(float(child_text(px, tag, "1") or 1) * 100, 4)), "number",
                                 tip="Percent", commit=to01(self._set(rel, px, tag, label))))
        self._add(g, Row("Use render cells", child_text(el, "use-render-cells", "0"), "bool",
                         commit=self._set(rel, el, "use-render-cells", "use render cells")))
        self._add(g, Row("Global", child_text(el, "global", "0"), "bool",
                         commit=self._set(rel, el, "global", "global layer")))
        opts = [b.capitalize() for b in BLEND]
        try:
            bi = int(float(child_text(el, "blend-mode", "0") or 0))
        except ValueError:
            bi = 0
        self._add(g, Row("Blend mode", opts[min(bi, len(opts) - 1)], "combo", opts,
                         lambda v: self._set(rel, el, "blend-mode", "blend mode")(str(opts.index(v)))))
        self._add(g, Row("Instances", str(len(layer.instances())), "ro"))
        g = self._group("Effects")
        owner = ("layer", layname, lname)
        self._fx_param_rows(g, owner)
        self._fallback_row(g, rel, el)
        if a is not None:
            self._link(g, "Effects", f"Add / edit ({len(E.effect_names(self.ctx.c2, owner))})",
                       lambda: a.edit_effects(owner))
        if a is not None:
            g = self._group("Layer")
            self._link(g, "", "Move up", lambda: a.move_layer(layname, lname, 1))
            self._link(g, "", "Move down", lambda: a.move_layer(layname, lname, -1))
            self._link(g, "", "Delete layer…", lambda: a.delete_layer(layname, lname))
            self._link(g, "", "Back to layout", lambda: self.show_target(Layout(self.ctx.proj, rel)))

    def _sheet(self, es: EventSheet) -> None:
        a = self.actions
        name = es.name
        g = self._group("Event sheet")
        self._add(g, Row("Name", name, "text", commit=(lambda v: self._edit(
            "Rename event sheet", lambda: E.rename_event_sheet(self.ctx.c2, name, v))) if a else None))
        inc = [i.text or "" for i in es.el.iter("include")]
        self._add(g, Row("Includes", ", ".join(inc) or "(none)", "ro"))
        users = [l.name for l in self.ctx.c2.layouts() if l.event_sheet == name]
        self._add(g, Row("Used by layouts", ", ".join(users) or "(none)", "ro"))

    # ---- project ----
    def _project(self) -> None:
        c2 = self.ctx.c2
        rel = self.ctx.proj.caproj_name
        root = c2.root
        g = self._group("Project properties")
        for tag, label in (("name", "Name"), ("version", "Version"), ("description", "Description"),
                           ("app-id", "ID"), ("author", "Author"), ("author-email", "Email"),
                           ("author-website", "Website")):
            if root.find(tag) is not None:
                self._add(g, Row(label, child_text(root, tag), "text", commit=self._set(rel, root, tag, label)))
        layouts = [l.name for l in c2.layouts()]
        if root.find("first-layout") is not None:
            self._add(g, Row("First layout", child_text(root, "first-layout") or "(default)", "combo",
                             ["(default)"] + layouts,
                             lambda v: self._set(rel, root, "first-layout", "first layout")("" if v == "(default)" else v)))
        if root.find("use-loader-layout") is not None:
            self._add(g, Row("Use loader layout", child_text(root, "use-loader-layout", "0"), "bool",
                             commit=self._set(rel, root, "use-loader-layout", "use loader layout")))
        if root.find("pixel-rounding") is not None:
            self._add(g, Row("Pixel rounding", child_text(root, "pixel-rounding", "0"), "bool",
                             commit=self._set(rel, root, "pixel-rounding", "pixel rounding")))
        if root.find("preview-effects") is not None:
            self._add(g, Row("Preview effects", child_text(root, "preview-effects", "1"), "bool",
                             commit=self._set(rel, root, "preview-effects", "preview effects")))
        ws = root.find("window-size")
        if ws is not None:
            g = self._group("Window size")
            self._add(g, Row("Window width", child_text(ws, "width"), "int", commit=self._set(rel, ws, "width", "window width")))
            self._add(g, Row("Window height", child_text(ws, "height"), "int", commit=self._set(rel, ws, "height", "window height")))
        cs = root.find("configuration-settings")
        if cs is not None:
            g = self._group("Configuration settings")
            for p in cs.findall("prop"):
                self._add(g, Row(p.get("name", ""), p.text or "", "text", commit=self._set(rel, p, None, p.get("name", ""))))
