"""Event sheet view and editor."""
from __future__ import annotations

import copy
import xml.etree.ElementTree as ET

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QUndoCommand
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from ..model.system_aces import generic_text, system_text
from ..model.aces import Ace, Catalog, Param, describe
from ..model.c2 import EventSheet, new_sid
from .context import Context, InsertElement, RemoveElement, SetAttr, SetText

ROLE = Qt.UserRole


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


# ---- describing ACEs ------------------------------------------------------------------

class AceIndex:
    """Looks up ACE definitions for conditions/actions in the event XML."""

    def __init__(self, ctx: Context, catalog: Catalog):
        self.ctx, self.cat = ctx, catalog
        self.used: dict[tuple[str, str, str, str], ET.Element] = {}   # (kind, plugin/System, behavior, id) -> example
        self._harvest()

    def _harvest(self) -> None:
        """ACEs already used anywhere in the project: valid ids even without a catalog."""
        for es in self.ctx.c2.event_sheets():
            try:
                root = es.el
            except Exception:
                continue
            for el in root.iter():
                if el.tag in ("condition", "action"):
                    key = (el.tag, self.plugin_of(el.get("type", "")), el.get("behavior", ""), el.get("id", ""))
                    self.used.setdefault(key, el)

    def plugin_of(self, type_name: str) -> str:
        if type_name == "System":
            return "System"
        ot = self.ctx.c2.object_type(type_name)
        if ot is not None:
            return ot.plugin
        fam = self.ctx.c2.family(type_name)
        return fam.plugin if fam is not None else type_name

    def behavior_id(self, type_name: str, behavior_name: str) -> str:
        ot = self.ctx.c2.object_type(type_name)
        candidates = [ot.el] if ot is not None else []
        fam = self.ctx.c2.family(type_name)
        if fam is not None:
            candidates.append(fam.el)
        for el in candidates:
            for b in el.iter():
                if b.get("name") == behavior_name:
                    for c in b.iter():
                        if c is not b and c.get("id"):
                            return c.get("id")
                    if b.get("id"):
                        return b.get("id")
        return behavior_name

    def can_invert(self, el: ET.Element) -> bool:
        """Construct 2 refuses to invert triggers (and conditions flagged
        cf_not_invertible). Without the plugin catalog (System conditions are
        never in it), fall back to C2's naming: every trigger is "On ..."."""
        a = self.ace(el)
        if a is not None:
            return not any(f in a.flags for f in ("cf_trigger", "cf_fake_trigger", "cf_not_invertible"))
        return not el.get("name", "").startswith("On ")

    def ace(self, el: ET.Element) -> Ace | None:
        if not self.cat:
            return None
        kind = el.tag
        typ, beh = el.get("type", ""), el.get("behavior")
        try:
            ace_id = int(el.get("id", ""))
        except ValueError:
            return None
        if beh:
            addon = self.cat.behaviors.get(self.behavior_id(typ, beh))
        else:
            addon = self.cat.plugins.get(self.plugin_of(typ))
        if addon is None:
            return None
        return (addon.conditions if kind == "condition" else addon.actions).get(ace_id)

    def text(self, el: ET.Element) -> str:
        typ = el.get("type", "")
        beh = el.get("behavior")
        params = [p.text or "" for p in el.findall("param")]
        my = f"{typ}: {beh}" if beh else typ
        ace = self.ace(el)
        if ace is not None:
            body = describe(ace, my, params, el.get("name", "?"))
        else:
            name = el.get("name", "?")
            body = (system_text(el.tag, name, params) if typ == "System" else None) or \
                generic_text(name, [(p.get("name", ""), p.text or "") for p in el.findall("param")])
        prefix = "✗ " if el.get("inverted") == "1" else ""
        if el.get("disabled") == "1":
            prefix = "⊘ " + prefix
        who = "" if (self.ace(el) and "{my}" in self.ace(el).display) else (f"{my}  " if typ != "System" else "System  ")
        return prefix + who + body


# ---- dialogs -------------------------------------------------------------------------------

class ParamDialog(QDialog):
    """Edit the parameters of one condition/action element (in place)."""

    def __init__(self, parent: QWidget, idx: AceIndex, el: ET.Element):
        super().__init__(parent)
        self.el, self.idx = el, idx
        ace = idx.ace(el)
        self.setWindowTitle(f"{el.get('type')}: {el.get('name')}")
        lay = QVBoxLayout(self)
        if ace and ace.desc:
            d = QLabel(ace.desc)
            d.setWordWrap(True)
            lay.addWidget(d)
        form = QFormLayout()
        lay.addLayout(form)
        self.editors: list[tuple[ET.Element, QWidget, Param | None]] = []
        for i, p in enumerate(el.findall("param")):
            pd = ace.params[i] if ace and i < len(ace.params) else None
            if pd and pd.kind in ("combo", "cmp") and (pd.options or pd.kind == "cmp"):
                w = QComboBox()
                opts = pd.options if pd.kind == "combo" else ["=", "≠", "<", "≤", ">", "≥"]
                w.addItems(opts)
                try:
                    w.setCurrentIndex(int(p.text or "0"))
                except ValueError:
                    pass
            elif pd and pd.kind in ("object", "layout", "layer", "animation") or (p.get("name", "").lower() in ("object", "layout")):
                w = QComboBox()
                w.setEditable(True)
                w.addItems(self._choices(pd.kind if pd else p.get("name", "").lower(), el))
                w.setCurrentText(p.text or "")
            else:
                w = QLineEdit(p.text or "")
            form.addRow(p.get("name", f"Param {i}"), w)
            self.editors.append((p, w, pd))
        if not self.editors:
            form.addRow(QLabel("(no parameters)"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _choices(self, kind: str, el: ET.Element) -> list[str]:
        c2 = self.idx.ctx.c2
        if kind == "object":
            return [t.name for t in c2.object_types()] + [f.name for f in c2.families()]
        if kind == "layout":
            return [l.name for l in c2.layouts()]
        if kind == "animation":
            ot = c2.object_type(el.get("type", ""))
            return [f'"{a.name}"' for a in ot.animations()] if ot else []
        if kind == "layer":
            names: list[str] = []
            for l in c2.layouts():
                names += [f'"{ly.name}"' for ly in l.layers() if f'"{ly.name}"' not in names]
            return names
        return []

    def apply(self) -> None:
        for p, w, _ in self.editors:
            if isinstance(w, QComboBox) and not w.isEditable():
                p.text = str(w.currentIndex())
            elif isinstance(w, QComboBox):
                p.text = w.currentText()
            else:
                p.text = w.text()


class AcePicker(QDialog):
    """Pick object -> condition/action, producing a new element."""

    def __init__(self, parent: QWidget, idx: AceIndex, kind: str):
        super().__init__(parent)
        self.idx, self.kind = idx, kind
        self.result_el: ET.Element | None = None
        self.setWindowTitle(f"Add {kind}")
        self.resize(640, 480)
        lay = QHBoxLayout(self)
        self.objs = QListWidget()
        self.aces = QListWidget()
        lay.addWidget(self.objs, 1)
        lay.addWidget(self.aces, 2)
        c2 = idx.ctx.c2
        entries = [("System", "")]
        for t in c2.object_types():
            entries.append((t.name, ""))
            for b in t.behaviors():
                if b.get("name"):
                    entries.append((t.name, b.get("name")))
        for f in c2.families():
            entries.append((f.name, ""))
        for name, beh in entries:
            it = QListWidgetItem(f"{name} ▸ {beh}" if beh else name)
            it.setData(ROLE, (name, beh))
            self.objs.addItem(it)
        self.objs.currentItemChanged.connect(self._fill)
        self.aces.itemDoubleClicked.connect(self._pick)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Vertical)
        bb.accepted.connect(lambda: self._pick(self.aces.currentItem()))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _fill(self, cur: QListWidgetItem | None) -> None:
        self.aces.clear()
        if cur is None:
            return
        name, beh = cur.data(ROLE)
        plugin = self.idx.plugin_of(name)
        seen: set[str] = set()
        cat = self.idx.cat
        addon = None
        if cat:
            addon = cat.behaviors.get(self.idx.behavior_id(name, beh)) if beh else cat.plugins.get(plugin)
        if addon is not None:
            store = addon.conditions if self.kind == "condition" else addon.actions
            for ace in sorted(store.values(), key=lambda a: (a.category, a.list_name)):
                it = QListWidgetItem(f"{ace.category} ▸ {ace.list_name}")
                it.setData(ROLE, ("ace", ace))
                it.setToolTip(ace.desc)
                self.aces.addItem(it)
                seen.add(str(ace.id))
        for (k, plug, b, ace_id), ex in sorted(self.idx.used.items(), key=lambda kv: kv[1].get("name", "")):
            if k == self.kind and plug == plugin and b == (beh or "") and ace_id not in seen:
                it = QListWidgetItem(f"{ex.get('name')}  (used in project)")
                it.setData(ROLE, ("example", ex))
                self.aces.addItem(it)
                seen.add(ace_id)
        if self.aces.count() == 0:
            self.aces.addItem(QListWidgetItem("(nothing known: set the Construct 2 install folder in Settings)"))

    def _pick(self, it: QListWidgetItem | None) -> None:
        if it is None or it.data(ROLE) is None:
            return
        name, beh = self.objs.currentItem().data(ROLE)
        what, obj = it.data(ROLE)
        el = ET.Element(self.kind)
        if what == "ace":
            ace: Ace = obj
            el.set("id", str(ace.id))
            el.set("name", ace.list_name)
            for i, p in enumerate(ace.params):
                pe = ET.SubElement(el, "param", {"id": str(i), "name": p.name})
                pe.text = p.default if p.default != "" else ("0" if p.kind in ("number", "combo", "cmp") else "")
        else:
            ex: ET.Element = obj
            el.set("id", ex.get("id", ""))
            el.set("name", ex.get("name", ""))
            for p in ex.findall("param"):
                ET.SubElement(el, "param", dict(p.attrib)).text = p.text
        el.set("type", name)
        if beh:
            el.set("behavior", beh)
        el.set("sid", new_sid(self.idx.ctx.proj))
        dlg = ParamDialog(self, self.idx, el)
        if dlg.exec() == QDialog.Accepted:
            dlg.apply()
            self.result_el = el
            self.accept()


class EventDialog(QDialog):
    """Edit one event block: its conditions and actions (on a copy)."""

    def __init__(self, parent: QWidget, idx: AceIndex, block: ET.Element):
        super().__init__(parent)
        self.idx = idx
        self.block = copy.deepcopy(block)
        self.setWindowTitle("Edit event")
        self.resize(820, 420)
        lay = QHBoxLayout(self)
        self.lists = {}
        for kind, title in (("condition", "Conditions"), ("action", "Actions")):
            col = QVBoxLayout()
            col.addWidget(QLabel(f"<b>{title}</b>"))
            lw = QListWidget()
            lw.itemDoubleClicked.connect(lambda _it, k=kind: self._edit(k))
            col.addWidget(lw)
            row = QHBoxLayout()
            for label, fn in (("Add…", self._add), ("Edit…", self._edit), ("Delete", self._delete),
                              ("↑", lambda k, d=-1: self._move(k, d)), ("↓", lambda k, d=1: self._move(k, d))):
                b = QPushButton(label)
                b.clicked.connect(lambda _=False, f=fn, k=kind: f(k))
                row.addWidget(b)
            if kind == "condition":
                b = QPushButton("Invert")
                b.clicked.connect(self._invert)
                row.addWidget(b)
            col.addLayout(row)
            lay.addLayout(col, 1)
            self.lists[kind] = lw
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Vertical)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._refresh()

    def _container(self, kind: str) -> ET.Element:
        tag = kind + "s"
        c = self.block.find(tag)
        if c is None:
            c = ET.Element(tag)
            # C2 order: conditions, actions, sub-events
            idx = 0 if kind == "condition" else (1 if self.block.find("conditions") is not None else 0)
            self.block.insert(idx, c)
        return c

    def _refresh(self) -> None:
        for kind, lw in self.lists.items():
            row = lw.currentRow()
            lw.clear()
            for el in self._container(kind).findall(kind):
                it = QListWidgetItem(self.idx.text(el))
                it.setData(ROLE, el)
                lw.addItem(it)
            lw.setCurrentRow(min(row, lw.count() - 1))

    def _cur(self, kind: str) -> ET.Element | None:
        it = self.lists[kind].currentItem()
        return it.data(ROLE) if it else None

    def _add(self, kind: str) -> None:
        p = AcePicker(self, self.idx, kind)
        if p.exec() == QDialog.Accepted and p.result_el is not None:
            self._container(kind).append(p.result_el)
            self._refresh()
            self.lists[kind].setCurrentRow(self.lists[kind].count() - 1)

    def _edit(self, kind: str) -> None:
        el = self._cur(kind)
        if el is None:
            return
        d = ParamDialog(self, self.idx, el)
        if d.exec() == QDialog.Accepted:
            d.apply()
            self._refresh()

    def _delete(self, kind: str) -> None:
        el = self._cur(kind)
        if el is not None:
            self._container(kind).remove(el)
            self._refresh()

    def _move(self, kind: str, d: int) -> None:
        el = self._cur(kind)
        if el is None:
            return
        c = self._container(kind)
        items = list(c)
        i = items.index(el)
        j = i + d
        if 0 <= j < len(items):
            c.remove(el)
            c.insert(j, el)
            self._refresh()
            self.lists[kind].setCurrentRow(j)

    def _invert(self) -> None:
        el = self._cur("condition")
        if el is None:
            return
        if el.get("inverted") != "1" and not self.idx.can_invert(el):
            QMessageBox.information(self, "Invert", "Triggers (\u201cOn \u2026\u201d conditions) cannot be inverted.")
            return
        if el.get("inverted") == "1":
            del el.attrib["inverted"]
        else:
            el.set("inverted", "1")
        self._refresh()


# ---- the sheet view ----------------------------------------------------------------------------

class EventSheetView(QTreeWidget):
    def __init__(self, ctx: Context, sheet: EventSheet, catalog: Catalog):
        super().__init__()
        self.ctx, self.sheet, self.catalog = ctx, sheet, catalog
        self.setColumnCount(2)
        self.setHeaderLabels(["Conditions", "Actions"])
        self.setUniformRowHeights(False)
        self.setWordWrap(True)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(self._double)
        self.header().resizeSection(0, 460)
        ctx.changed.connect(self._on_changed)
        self.rebuild()

    @property
    def rel(self) -> str:
        return self.sheet.rel

    def _on_changed(self, rel: str) -> None:
        if rel == self.rel:
            self.rebuild()

    def rebuild(self) -> None:
        self.idx = AceIndex(self.ctx, self.catalog)
        sel = self.currentItem().data(0, ROLE)[0] if self.currentItem() and self.currentItem().data(0, ROLE) else None
        expanded = {id(el) for el, it in getattr(self, "_items", {}).items() if it.isExpanded()} if hasattr(self, "_items") else None
        self.clear()
        self._items: dict[ET.Element, QTreeWidgetItem] = {}
        self._evno = 0
        self._fill(None, self.sheet.events, 0)
        if expanded is None:
            self.expandAll()
        else:
            for el, it in self._items.items():
                it.setExpanded(id(el) in expanded or True)
        if sel is not None and sel in self._items:
            self.setCurrentItem(self._items[sel])

    def _fill(self, parent_item: QTreeWidgetItem | None, container: ET.Element, depth: int) -> None:
        n = 0
        for el in container:
            it = QTreeWidgetItem()
            it.setData(0, ROLE, (el, container))
            t = el.tag
            if t == "event-block":
                n += 1
                conds = el.find("conditions")
                acts = el.find("actions")
                joiner = "\n— or —\n" if el.get("any") == "1" else "\n"
                ctext = joiner.join(self.idx.text(c) for c in (conds if conds is not None else [])) or "(every tick)"
                atext = "\n".join(self.idx.text(a) for a in (acts if acts is not None else []))
                self._evno += 1
                it.setText(0, f"{self._evno}.  {ctext}")
                it.setText(1, atext)
                if el.get("disabled") == "1":
                    self._grey(it)
                self._add(parent_item, it, el)
                subs = el.find("sub-events")
                if subs is not None:
                    self._fill(it, subs, depth + 1)
            elif t == "event-group":
                title = el.get("title", "")
                desc = el.get("description", "")
                it.setText(0, f"▣ Group: {title}" + (f" — {desc}" if desc else ""))
                it.setFirstColumnSpanned(True)
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
                it.setBackground(0, QBrush(QColor(210, 220, 240)))
                if el.get("inactive") == "1":
                    self._grey(it)
                self._add(parent_item, it, el)
                inner = el.find("sub-events")
                self._fill(it, inner if inner is not None else el, depth + 1)
            elif t == "comment":
                it.setText(0, el.text or "")
                it.setFirstColumnSpanned(True)
                it.setBackground(0, QBrush(QColor(255, 250, 200)))
                self._add(parent_item, it, el)
            elif t == "variable":
                kind = "Constant" if el.get("constant") == "1" else ("Static" if el.get("static") == "1" else ("Global" if depth == 0 else "Local"))
                val = el.text or ""
                if el.get("type") == "text":
                    val = f'"{val}"'
                it.setText(0, f"{kind} {el.get('type', 'number')} {el.get('name', '')} = {val}")
                it.setFirstColumnSpanned(True)
                self._add(parent_item, it, el)
            elif t == "include":
                it.setText(0, f"Include event sheet ‘{el.text or ''}’")
                it.setFirstColumnSpanned(True)
                f = it.font(0)
                f.setItalic(True)
                it.setFont(0, f)
                self._add(parent_item, it, el)
            elif t in ("conditions", "actions", "sub-events"):
                continue
            else:
                it.setText(0, f"<{t}>")
                it.setFirstColumnSpanned(True)
                self._add(parent_item, it, el)

    def _add(self, parent: QTreeWidgetItem | None, it: QTreeWidgetItem, el: ET.Element) -> None:
        if parent is None:
            self.addTopLevelItem(it)
        else:
            parent.addChild(it)
        self._items[el] = it

    def _grey(self, it: QTreeWidgetItem) -> None:
        for c in (0, 1):
            it.setForeground(c, QBrush(QColor(140, 140, 140)))
            f = it.font(c)
            f.setItalic(True)
            it.setFont(c, f)

    # ---- editing ----
    def _cur(self) -> tuple[ET.Element, ET.Element] | None:
        it = self.currentItem()
        return it.data(0, ROLE) if it else None

    def _double(self, it: QTreeWidgetItem, col: int) -> None:
        el, parent = it.data(0, ROLE)
        if el.tag == "event-block":
            self.edit_event(el, parent)
        elif el.tag == "comment":
            self.edit_comment(el)
        elif el.tag == "variable":
            self.edit_variable(el)
        elif el.tag == "event-group":
            self.edit_group(el)

    def edit_event(self, el: ET.Element, parent: ET.Element) -> None:
        d = EventDialog(self, self.idx, el)
        if d.exec() == QDialog.Accepted:
            self.ctx.undo.push(ReplaceElement(self.ctx, self.rel, parent, el, d.block, "Edit event"))

    def edit_comment(self, el: ET.Element) -> None:
        text, ok = QInputDialog.getMultiLineText(self, "Comment", "Text:", el.text or "")
        if ok:
            self.ctx.undo.push(SetText(self.ctx, self.rel, el, None, text, "Edit comment"))

    def edit_variable(self, el: ET.Element) -> None:
        val, ok = QInputDialog.getText(self, "Variable", f"Initial value of {el.get('name')}:", text=el.text or "")
        if ok:
            self.ctx.undo.push(SetText(self.ctx, self.rel, el, None, val, "Edit variable"))

    def edit_group(self, el: ET.Element) -> None:
        title, ok = QInputDialog.getText(self, "Group", "Title:", text=el.get("title", ""))
        if ok:
            self.ctx.undo.push(SetAttr(self.ctx, self.rel, el, "title", title, "Rename group"))

    def _new_block(self) -> ET.Element:
        b = ET.Element("event-block", {"sid": new_sid(self.ctx.proj)})
        ET.SubElement(b, "conditions")
        ET.SubElement(b, "actions")
        return b

    def _insert_after_current(self, new: ET.Element, label: str) -> None:
        cur = self._cur()
        if cur is None:
            parent, index = self.sheet.events, len(self.sheet.events)
        else:
            el, parent = cur
            index = list(parent).index(el) + 1
        self.ctx.undo.push(InsertElement(self.ctx, self.rel, parent, new, index, label))

    def _menu(self, pos) -> None:
        cur = self._cur()
        m = QMenu(self)
        m.addAction("Add event", lambda: self._add_event())
        if cur and cur[0].tag in ("event-block", "event-group"):
            m.addAction("Add sub-event", self._add_sub_event)
        m.addAction("Add comment", self._add_comment)
        m.addAction("Add group", self._add_group)
        if cur:
            el, parent = cur
            m.addSeparator()
            if el.tag == "event-block":
                m.addAction("Edit event…", lambda: self.edit_event(el, parent))
                dis = el.get("disabled") == "1"
                m.addAction("Enable" if dis else "Disable",
                            lambda: self.ctx.undo.push(SetAttr(self.ctx, self.rel, el, "disabled", None if dis else "1",
                                                               "Toggle event")))
                anyb = el.get("any") == "1"
                m.addAction("Make 'and' block" if anyb else "Make 'or' block",
                            lambda: self.ctx.undo.push(SetAttr(self.ctx, self.rel, el, "any", None if anyb else "1",
                                                               "Toggle or-block")))
            m.addAction("Move up", lambda: self._move(-1))
            m.addAction("Move down", lambda: self._move(1))
            m.addAction("Delete", lambda: self.ctx.undo.push(RemoveElement(self.ctx, self.rel, parent, el)))
        m.exec(self.viewport().mapToGlobal(pos))

    def _add_event(self) -> None:
        b = self._new_block()
        d = EventDialog(self, self.idx, b)
        if d.exec() == QDialog.Accepted:
            self._insert_after_current(d.block, "Add event")

    def _add_sub_event(self) -> None:
        el, _ = self._cur()
        subs = el.find("sub-events")
        b = self._new_block()
        d = EventDialog(self, self.idx, b)
        if d.exec() != QDialog.Accepted:
            return
        self.ctx.undo.beginMacro("Add sub-event")
        if subs is None:
            subs = ET.Element("sub-events")
            self.ctx.undo.push(InsertElement(self.ctx, self.rel, el, subs, len(el), "Add sub-event"))
        self.ctx.undo.push(InsertElement(self.ctx, self.rel, subs, d.block, len(subs), "Add sub-event"))
        self.ctx.undo.endMacro()

    def _add_comment(self) -> None:
        text, ok = QInputDialog.getMultiLineText(self, "Add comment", "Text:")
        if ok and text:
            c = ET.Element("comment")
            c.text = text
            self._insert_after_current(c, "Add comment")

    def _add_group(self) -> None:
        title, ok = QInputDialog.getText(self, "Add group", "Title:")
        if ok and title:
            g = ET.Element("event-group", {"description": "", "inactive": "0",
                                           "sid": new_sid(self.ctx.proj), "title": title})
            ET.SubElement(g, "sub-events")
            self._insert_after_current(g, "Add group")

    def _move(self, d: int) -> None:
        el, parent = self._cur()
        items = list(parent)
        i = items.index(el)
        j = i + d
        while 0 <= j < len(items) and items[j].tag not in ("event-block", "event-group", "comment", "variable", "include"):
            j += d
        if not 0 <= j < len(items):
            return
        self.ctx.undo.beginMacro("Move event")
        self.ctx.undo.push(RemoveElement(self.ctx, self.rel, parent, el))
        self.ctx.undo.push(InsertElement(self.ctx, self.rel, parent, el, j))
        self.ctx.undo.endMacro()
