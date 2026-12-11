"""Properties bar: editable fields for the selected thing."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ..model.c2 import Instance, Layout, ObjectType, fmt_num
from ..model.xmlio import child_text
from .context import Context, SetText

ROLE = Qt.UserRole


class PropertiesView(QTreeWidget):
    def __init__(self, ctx: Context):
        super().__init__()
        self.ctx = ctx
        self.target = None
        self.setColumnCount(2)
        self.setHeaderLabels(["Property", "Value"])
        self.setAlternatingRowColors(True)
        self.header().resizeSection(0, 150)
        self.itemChanged.connect(self._edited)
        ctx.changed.connect(self._schedule_refresh)
        self._building = False
        self._pending = False

    def _schedule_refresh(self, _rel: str = "") -> None:
        # never rebuild inside our own itemChanged handler (it deletes the edited row)
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._refresh)

    def _refresh(self) -> None:
        self._pending = False
        self.show_target(self.target)

    def show_target(self, target) -> None:
        self.target = target
        self._building = True
        self.clear()
        try:
            if isinstance(target, Instance):
                self._instance(target)
            elif isinstance(target, Layout):
                self._layout(target)
            elif isinstance(target, ObjectType):
                self._objtype(target)
            elif isinstance(target, list):
                self._group(f"{len(target)} instances selected")
            elif target == "project" and self.ctx.c2 is not None:
                self._project()
        finally:
            self._building = False
        self.expandAll()

    # rows ------------------------------------------------------------------------------
    def _group(self, title: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem([title])
        it.setFirstColumnSpanned(True)
        f = it.font(0)
        f.setBold(True)
        it.setFont(0, f)
        # theme-aware (works in light and dark themes)
        it.setBackground(0, self.palette().brush(QPalette.Button))
        it.setForeground(0, self.palette().brush(QPalette.ButtonText))
        self.addTopLevelItem(it)
        return it

    def _row(self, group: QTreeWidgetItem, label: str, value: str, edit=None) -> QTreeWidgetItem:
        """edit = (rel, parent_element, tag, kind) or None for read-only."""
        it = QTreeWidgetItem([label, value])
        if edit is not None:
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            it.setData(1, ROLE, edit)
        else:
            it.setForeground(1, self.palette().brush(QPalette.Disabled, QPalette.Text))
        group.addChild(it)
        return it

    def _instance(self, inst: Instance) -> None:
        rel = inst.layout.rel
        g = self._group("Instance")
        self._row(g, "Object type", inst.type)
        self._row(g, "UID", str(inst.uid))
        w = inst.el.find("world")
        if w is not None:
            g = self._group("Common")
            for tag, label in (("x", "X"), ("y", "Y"), ("width", "Width"), ("height", "Height"),
                               ("angle", "Angle"), ("opacity", "Opacity"), ("z", "Z elevation")):
                if w.find(tag) is not None:
                    self._row(g, label, child_text(w, tag), (rel, w, tag, "number"))
        props = inst.el.find("properties")
        if props is not None and len(props):
            g = self._group("Properties")
            for p in props:
                self._row(g, p.tag.replace("-", " ").capitalize(), p.text or "", (rel, props, p.tag, "text"))
        ivs = inst.el.find("instance-variables")
        if ivs is not None and len(ivs):
            g = self._group("Instance variables")
            for v in ivs:
                self._row(g, v.tag, v.text or "", (rel, ivs, v.tag, "text"))
        bi = inst.el.find("behavior-instances")
        if bi is not None and len(bi):
            g = self._group("Behaviors")
            for b in bi:
                bp = b.find("properties")
                name = b.get("type", b.tag)
                if bp is None:
                    continue
                for p in bp:
                    self._row(g, f"{name}: {p.tag}", p.text or "", (rel, bp, p.tag, "text"))

    def _layout(self, lay: Layout) -> None:
        rel = lay.rel
        g = self._group("Layout")
        self._row(g, "Name", lay.name)
        self._row(g, "Event sheet", lay.event_sheet, (rel, lay.el, "event-sheet", "text"))
        s = lay.el.find("size")
        if s is not None:
            self._row(g, "Width", child_text(s, "width"), (rel, s, "width", "number"))
            self._row(g, "Height", child_text(s, "height"), (rel, s, "height", "number"))
        m = lay.el.find("margins")
        if m is not None:
            self._row(g, "Margin X", child_text(m, "horizontal"), (rel, m, "horizontal", "number"))
            self._row(g, "Margin Y", child_text(m, "vertical"), (rel, m, "vertical", "number"))
        g = self._group("Layers")
        for l in lay.layers():
            self._row(g, l.name, f"{len(l.instances())} instances" + ("" if l.visible else " (hidden)"))

    def _objtype(self, ot: ObjectType) -> None:
        g = self._group("Object type")
        self._row(g, "Name", ot.name)
        self._row(g, "Plugin", ot.plugin)
        self._row(g, "Folder", " / ".join(ot.folder_path) or "(root)")
        anims = ot.animations()
        if anims:
            g = self._group("Animations")
            for a in anims:
                self._row(g, a.name, f"{len(a.frames)} frame(s), speed {fmt_num(a.speed)}" + (", loop" if a.loop else ""))
        ivs = ot.instance_variables()
        if ivs:
            g = self._group("Instance variables")
            for v in ivs:
                self._row(g, v.get("name", ""), f"{v.get('type', '')}" + (f" — {v.get('comment')}" if v.get("comment") else ""))
        bs = ot.behaviors()
        if bs:
            g = self._group("Behaviors")
            for b in bs:
                self._row(g, b.get("name", b.tag), "")

    def _project(self) -> None:
        c2 = self.ctx.c2
        rel = self.ctx.proj.caproj_name
        root = c2.root
        g = self._group("Project")
        for tag, label in (("name", "Name"), ("description", "Description"), ("version", "Version"),
                           ("author", "Author"), ("author-email", "Email"), ("author-website", "Website"),
                           ("app-id", "ID")):
            if root.find(tag) is not None:
                self._row(g, label, child_text(root, tag), (rel, root, tag, "text"))
        ws = root.find("window-size")
        if ws is not None:
            self._row(g, "Window width", child_text(ws, "width"), (rel, ws, "width", "number"))
            self._row(g, "Window height", child_text(ws, "height"), (rel, ws, "height", "number"))
        cs = root.find("configuration-settings")
        if cs is not None:
            g = self._group("Configuration settings")
            for p in cs.findall("prop"):
                self._row(g, p.get("name", ""), p.text or "", (rel, p, None, "text"))

    # editing -------------------------------------------------------------------------------
    def _edited(self, it: QTreeWidgetItem, col: int) -> None:
        if self._building or col != 1:
            return
        edit = it.data(1, ROLE)
        if not edit:
            return
        rel, parent, tag, kind = edit
        value = it.text(1).strip() if kind == "number" else it.text(1)
        if kind == "number":
            try:
                value = fmt_num(float(value))
            except ValueError:
                self._schedule_refresh()   # reject non-numbers: show the old value again
                return
        old = parent.text if tag is None else child_text(parent, tag)
        if value == old:
            return
        self.ctx.undo.push(SetText(self.ctx, rel, parent, tag, value, f"Set {it.text(0)}"))
