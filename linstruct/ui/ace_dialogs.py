"""Construct 2 style choosers: object -> condition/action -> parameters, plus
the expression picker and the small dialogs for variables, groups, comments
and includes."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QStackedWidget,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..model import builtin_aces as B
from ..model.aces import CMP, Ace, Catalog, Param, describe, flags_value
from ..model.c2 import new_sid
from .context import Context
from .icons import behavior_pixmap, glyph, type_icon, type_pixmap

ROLE = Qt.UserRole

_KIND = {"instvar": "instancevar"}


def _from_builtin(b: B.BAce) -> Ace:
    flags = []
    if b.trigger:
        flags.append("cf_trigger")
    if b.fake_trigger:
        flags.append("cf_fake_trigger")
    if b.not_invertible:
        flags.append("cf_not_invertible")
    if b.looping:
        flags.append("cf_looping")
    params = [Param(_KIND.get(p.kind, p.kind), p.name, "", p.default, list(p.options)) for p in b.params]
    a = Ace(b.kind, b.id, " | ".join(flags) or "0", b.name, b.category, b.display, "", b.script, params)
    return a


_BUILTIN_ACES = {(b.owner, b.kind, b.id): _from_builtin(b) for b in B.BUILTIN}
_lang_applied: set[str] = set()


def apply_language(cat: Catalog | None) -> None:
    """Descriptions, C2's display sentences and option names from the install's language file."""
    root = str(cat.root) if cat and cat.root else ""
    if not root or root in _lang_applied:
        return
    _lang_applied.add(root)
    from ..model import c2lang
    texts = c2lang.load(root)
    for key, a in _BUILTIN_ACES.items():
        t = texts.get(key)
        if not t:
            continue
        a.desc = t["desc"]
        if t["display"]:
            a.display = t["display"] if key[0] == "System" else "{my} " + t["display"]
        for p, (_n, pdesc, opts) in zip(a.params, t["params"]):
            p.desc = pdesc
            if p.kind == "combo" and opts and len(opts) == len(p.options or opts):
                p.options = opts


def is_trigger(a: Ace | None) -> bool:
    return a is not None and ("cf_trigger" in a.flags or "cf_fake_trigger" in a.flags)


def _hidden(a: Ace) -> bool:
    return "deprecated" in a.flags


# ---- looking things up -------------------------------------------------------------------------

class AceIndex:
    """ACE definitions for the conditions/actions in the event XML: System and the
    common ones built in, plugins/behaviors from the Construct 2 install, and
    anything else already used in the project."""

    def __init__(self, ctx: Context, catalog: Catalog):
        self.ctx, self.cat = ctx, catalog
        apply_language(catalog)
        self.used: dict[tuple[str, str, str, str], ET.Element] = {}   # (kind, plugin/System, behavior id, id) -> example
        self._fam_cache: dict[str, list] = {}
        self._harvest()

    @property
    def c2(self):
        return self.ctx.c2

    def _harvest(self) -> None:
        for es in self.c2.event_sheets():
            try:
                root = es.el
            except Exception:
                continue
            for el in root.iter():
                if el.tag in ("condition", "action"):
                    beh = el.get("behavior", "")
                    key = (el.tag, self.plugin_of(el.get("type", "")),
                           self.behavior_id(el.get("type", ""), beh) if beh else "", el.get("id", ""))
                    self.used.setdefault(key, el)

    # objects -------------------------------------------------------------------
    def plugin_of(self, type_name: str) -> str:
        if type_name == "System":
            return "System"
        ot = self.c2.object_type(type_name)
        if ot is not None:
            return ot.plugin
        fam = self.c2.family(type_name)
        return fam.plugin if fam is not None else type_name

    def is_family(self, name: str) -> bool:
        return self.c2.object_type(name) is None and self.c2.family(name) is not None

    def families_of(self, name: str) -> list:
        if name not in self._fam_cache:
            self._fam_cache[name] = [f for f in self.c2.families() if name in f.members]
        return self._fam_cache[name]

    def _owner_elements(self, name: str) -> list[ET.Element]:
        """The object type/family element, plus the families it belongs to."""
        ot = self.c2.object_type(name)
        if ot is not None:
            return [ot.el] + [f.el for f in self.families_of(name)]
        fam = self.c2.family(name)
        return [fam.el] if fam is not None else []

    def behaviors_of(self, name: str) -> list[tuple[str, str]]:
        """(behavior name, behavior id) available on an object (incl. family behaviors)."""
        out: list[tuple[str, str]] = []
        for el in self._owner_elements(name):
            bs = el.find("behaviors")
            for bt in (bs if bs is not None else []):
                b = bt.find("behavior")
                if bt.get("name") and (bt.get("name"), b.get("id") if b is not None else "") not in out:
                    out.append((bt.get("name"), b.get("id", "") if b is not None else ""))
        return out

    def behavior_id(self, type_name: str, behavior_name: str) -> str:
        for n, bid in self.behaviors_of(type_name):
            if n == behavior_name:
                return bid
        return behavior_name

    def instvars_of(self, name: str) -> list[str]:
        out: list[str] = []
        for el in self._owner_elements(name):
            iv = el.find("instance-variables")
            for v in (iv if iv is not None else []):
                if v.get("name") and v.get("name") not in out:
                    out.append(v.get("name"))
        return out

    def plugin_addon(self, name: str):
        return self.cat.plugins.get(self.plugin_of(name)) if self.cat else None

    def plugin_flags(self, name: str) -> int | None:
        a = self.plugin_addon(name)
        return flags_value(a.settings.get("flags")) if a is not None else None

    def objects(self) -> list[str]:
        """System, then object types and families in alphabetical order (like C2)."""
        names = sorted((t.name for t in self.c2.object_types()), key=str.lower)
        fams = sorted((f.name for f in self.c2.families()), key=str.lower)
        return ["System"] + names + fams

    # definitions ---------------------------------------------------------------
    def ace(self, el: ET.Element) -> Ace | None:
        kind = el.tag
        typ, beh = el.get("type", ""), el.get("behavior")
        try:
            ace_id = int(el.get("id", ""))
        except ValueError:
            return None
        if typ == "System":
            return _BUILTIN_ACES.get(("System", kind, ace_id))
        if not beh and ace_id < 0:
            return _BUILTIN_ACES.get(("common", kind, ace_id))
        if not self.cat:
            return None
        addon = self.cat.behaviors.get(self.behavior_id(typ, beh)) if beh else self.cat.plugins.get(self.plugin_of(typ))
        if addon is None:
            return None
        return (addon.conditions if kind == "condition" else addon.actions).get(ace_id)

    def can_invert(self, el: ET.Element) -> bool:
        """Construct 2 refuses to invert triggers (and cf_not_invertible ones)."""
        a = self.ace(el)
        if a is not None:
            return not any(f in a.flags for f in ("cf_trigger", "cf_fake_trigger", "cf_not_invertible"))
        return not el.get("name", "").startswith("On ")

    def flags(self, el: ET.Element) -> set[str]:
        a = self.ace(el)
        out = set()
        if a is not None:
            if is_trigger(a):
                out.add("trigger")
            if "cf_looping" in a.flags:
                out.add("loop")
        elif el.tag == "condition" and el.get("name", "").startswith("On "):
            out.add("trigger")
        return out

    def parts(self, el: ET.Element) -> tuple[str, str]:
        """(object column, sentence) as the event sheet shows them."""
        typ = el.get("type", "")
        beh = el.get("behavior")
        params = [p.text or "" for p in el.findall("param")]
        ace = self.ace(el)
        if ace is not None and ace.display:
            disp = ace.display
            if beh:
                disp = disp.replace("{my}", beh)
            else:
                disp = re.sub(r"\s*\{my\}\s*", " ", disp).strip()
            a2 = Ace(ace.kind, ace.id, ace.flags, ace.list_name, ace.category, disp, ace.desc, ace.script, ace.params)
            body = describe(a2, beh or typ, params, el.get("name", "?"))
            body = body[:1].upper() + body[1:] if body else body
            if beh and not body.startswith(beh):
                body = f"{beh}: {body}"
        else:
            from ..model.system_aces import generic_text, system_text
            name = el.get("name", "?")
            body = (system_text(el.tag, name, params) if typ == "System" else None) or \
                generic_text(name, [(p.get("name", ""), p.text or "") for p in el.findall("param")])
            if beh:
                body = f"{beh}: {body}"
        return typ, body

    def text(self, el: ET.Element) -> str:
        who, body = self.parts(el)
        prefix = "✗ " if el.get("inverted") == "1" else ""
        if el.get("disabled") == "1":
            prefix = "⊘ " + prefix
        return f"{prefix}{who}  {body}"

    # choosing ------------------------------------------------------------------
    def choices(self, obj: str, kind: str) -> list[tuple[str, Ace, str]]:
        """(category, ACE, behavior name) the object offers for a new condition/action."""
        out: list[tuple[str, Ace, str]] = []
        seen: set[tuple[str, int]] = set()

        def add(cat: str, a: Ace, beh: str) -> None:
            if (beh, a.id) in seen or _hidden(a):
                return
            seen.add((beh, a.id))
            out.append((cat, a, beh))
        if obj == "System":
            for b in B.system(kind):
                add(b.category, _BUILTIN_ACES[("System", kind, b.id)], "")
            plugin = "System"
        else:
            plugin = self.plugin_of(obj)
            addon = self.plugin_addon(obj)
            if addon is not None:
                store = addon.conditions if kind == "condition" else addon.actions
                for a in sorted(store.values(), key=lambda a: (a.category.lower(), a.id)):
                    add(a.category or addon.name, a, "")
            fl = self.plugin_flags(obj)
            single = fl is not None and bool(fl & 1)
            for b in B.common_for(kind, fl, bool(self.instvars_of(obj)), not single):
                if single and b.category == "Misc":
                    continue
                add(b.category, _BUILTIN_ACES[("common", kind, b.id)], "")
            for bname, bid in self.behaviors_of(obj):
                baddon = self.cat.behaviors.get(bid) if self.cat else None
                if baddon is None:
                    continue
                store = baddon.conditions if kind == "condition" else baddon.actions
                for a in sorted(store.values(), key=lambda a: a.id):
                    add(bname, a, bname)
        # anything else this project already uses for such objects
        for (k, plug, bid, ace_id), ex in sorted(self.used.items(), key=lambda kv: kv[1].get("name", "")):
            if k != kind or plug != plugin:
                continue
            beh = ""
            if bid:
                beh = next((n for n, i in self.behaviors_of(obj) if i == bid), "")
                if not beh:
                    continue
            try:
                iid = int(ace_id)
            except ValueError:
                continue
            if (beh, iid) in seen:
                continue
            params = [Param("any", p.get("name", ""), "", p.text or "") for p in ex.findall("param")]
            a = Ace(kind, iid, "0", ex.get("name", "?"), "Used in this project", "", "", "", params)
            add(beh or "Used in this project", a, beh)
        return out

    def new_element(self, kind: str, obj: str, ace: Ace, behavior: str = "") -> ET.Element:
        el = ET.Element(kind)
        el.set("id", str(ace.id))
        el.set("name", ace.list_name)
        el.set("sid", new_sid(self.ctx.proj))
        el.set("type", obj)
        if behavior:
            el.set("behavior", behavior)
        for i, p in enumerate(ace.params):
            pe = ET.SubElement(el, "param", {"id": str(i), "name": p.name})
            pe.text = default_param_text(self, obj, p)
        return el

    # variables / scopes ----------------------------------------------------------
    def global_variables(self) -> list[tuple[str, str]]:
        out = []
        for es in self.c2.event_sheets():
            try:
                ev = es.events
            except Exception:
                continue
            for v in ev.findall("variable"):
                out.append((v.get("name", ""), v.get("type", "number")))
        return out

    def group_titles(self) -> list[str]:
        out = []
        for es in self.c2.event_sheets():
            try:
                root = es.el
            except Exception:
                continue
            out += [g.get("title", "") for g in root.iter("event-group")]
        return sorted(set(out), key=str.lower)

    def layer_names(self) -> list[str]:
        names: list[str] = []
        for lay in self.c2.layouts():
            for ly in lay.layers():
                if ly.name not in names:
                    names.append(ly.name)
        return names

    def sound_names(self, folder: str | None = None) -> list[str]:
        out = []
        for rel in self.ctx.proj.files:
            r = rel.replace("\\", "/")
            top = r.split("/", 1)[0]
            if top in ("Sounds", "Music") and (folder is None or folder == top):
                stem = Path(r).stem
                if stem not in out:
                    out.append(stem)
        return sorted(out, key=str.lower)

    def project_files(self) -> list[str]:
        return sorted({Path(r.replace("\\", "/")).name for r in self.ctx.proj.files
                       if r.replace("\\", "/").startswith("Files/")}, key=str.lower)

    # expressions -----------------------------------------------------------------
    def system_expressions(self) -> list[tuple[str, int]]:
        if getattr(self, "_sysexp", None) is None:
            self._sysexp = []
            root = self.cat.root if self.cat else None
            src = ""
            if root is not None:
                f = Path(root) / "exporters" / "html5" / "system.js"
                if f.is_file():
                    src = f.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r'SysExps\.prototype(?:\.(\w+)|\["(\w+)"\])\s*=\s*function\s*\(([^)]*)\)', src):
                name = m.group(1) or m.group(2)
                n = max(0, len([a for a in m.group(3).split(",") if a.strip()]) - 1)
                self._sysexp.append((name, n))
            if not self._sysexp:   # minimal fallback without an install
                self._sysexp = [(n, a) for n, a in (("random", 1), ("int", 1), ("float", 1), ("str", 1), ("abs", 1),
                                ("round", 1), ("floor", 1), ("ceil", 1), ("min", 2), ("max", 2), ("lerp", 3),
                                ("dt", 0), ("time", 0), ("loopindex", 0), ("len", 1), ("layoutname", 0))]
            self._sysexp.sort(key=lambda t: t[0])
        return self._sysexp

    def expressions(self, obj: str) -> list[tuple[str, str, str]]:
        """(category, text to insert, description) for an object (or System)."""
        if obj == "System":
            return [("System", f"{n}(" + ", ".join("…" for _ in range(a)) + ")" if a else n, "")
                    for n, a in self.system_expressions()]
        out = []
        addon = self.plugin_addon(obj)
        if addon is not None:
            for a in sorted(addon.expressions.values(), key=lambda a: (a.category, a.display)):
                if _hidden(a):
                    continue
                args = "(" + ", ".join(p.name for p in a.params) + ")" if a.params else ""
                out.append((a.category or addon.name, f"{obj}.{a.display}{args}", a.desc))
        fl = self.plugin_flags(obj)
        common = [("Size & Position", n, fl is None or bool(fl & 4)) for n in ("X", "Y")]
        common += [("Size & Position", n, fl is None or bool(fl & 8)) for n in ("Width", "Height")]
        common += [("Size & Position", n, fl is None or bool(fl & 4)) for n in ("BBoxLeft", "BBoxTop", "BBoxRight", "BBoxBottom")]
        common += [("Angle", "Angle", fl is None or bool(fl & 16)), ("Appearance", "Opacity", fl is None or bool(fl & 32))]
        common += [("Z Order", n, fl is None or bool(fl & 256)) for n in ("LayerName", "LayerNumber", "ZIndex")]
        common += [("Misc", n, fl is None or not fl & 1) for n in ("Count", "PickedCount", "UID", "IID", "AsJSON")]
        out += [(c, f"{obj}.{n}", "") for c, n, ok in common if ok]
        out += [("Instance variables", f"{obj}.{v}", "") for v in self.instvars_of(obj)]
        for bname, bid in self.behaviors_of(obj):
            baddon = self.cat.behaviors.get(bid) if self.cat else None
            if baddon is None:
                continue
            for a in sorted(baddon.expressions.values(), key=lambda a: a.display):
                args = "(" + ", ".join(p.name for p in a.params) + ")" if a.params else ""
                out.append((bname, f"{obj}.{bname}.{a.display}{args}", a.desc))
        return out


def default_param_text(idx: AceIndex, obj: str, p: Param) -> str:
    if p.kind in ("cmp", "combo"):
        return p.default if p.default.strip().lstrip("-").isdigit() else "0"
    if p.kind == "key":
        return "32 (Space)"
    if p.kind == "object":
        return ""
    if p.kind == "layout":
        lays = idx.c2.layouts()
        return lays[0].name if lays else ""
    if p.kind == "instancevar":
        ivs = idx.instvars_of(obj)
        return ivs[0] if ivs else ""
    if p.kind == "variable":
        gv = idx.global_variables()
        return gv[0][0] if gv else ""
    if p.kind == "variadic":
        return ""
    if p.default != "":
        return p.default
    if p.kind == "string":
        return '""'
    if p.kind in ("number", "any", "layer"):
        return "0"
    return ""


# ---- parameter editors -------------------------------------------------------------------------

JS_KEYS = {Qt.Key_Space: (32, "Space"), Qt.Key_Return: (13, "Return"), Qt.Key_Enter: (13, "Return"),
           Qt.Key_Escape: (27, "Escape"), Qt.Key_Left: (37, "Left arrow"), Qt.Key_Up: (38, "Up arrow"),
           Qt.Key_Right: (39, "Right arrow"), Qt.Key_Down: (40, "Down arrow"), Qt.Key_Shift: (16, "Shift"),
           Qt.Key_Control: (17, "Control"), Qt.Key_Alt: (18, "Alt"), Qt.Key_Tab: (9, "Tab"),
           Qt.Key_Backspace: (8, "Backspace"), Qt.Key_Delete: (46, "Delete"), Qt.Key_Insert: (45, "Insert"),
           Qt.Key_Home: (36, "Home"), Qt.Key_End: (35, "End"), Qt.Key_PageUp: (33, "Page up"),
           Qt.Key_PageDown: (34, "Page down"), Qt.Key_Pause: (19, "Pause"), Qt.Key_CapsLock: (20, "Caps lock")}


def js_key(key: int) -> tuple[int, str] | None:
    if Qt.Key_A <= key <= Qt.Key_Z:
        return 65 + key - Qt.Key_A, chr(ord("A") + key - Qt.Key_A)
    if Qt.Key_0 <= key <= Qt.Key_9:
        return 48 + key - Qt.Key_0, chr(ord("0") + key - Qt.Key_0)
    if Qt.Key_F1 <= key <= Qt.Key_F12:
        return 112 + key - Qt.Key_F1, f"F{key - Qt.Key_F1 + 1}"
    return JS_KEYS.get(key)


class KeyEdit(QLineEdit):
    """Press a key to choose it (stored like Construct 2: "32 (Space)")."""

    def __init__(self, text: str):
        super().__init__(text)
        self.setReadOnly(True)
        self.setPlaceholderText("Press a key…")
        self.setToolTip("Click here and press the key")

    def keyPressEvent(self, e) -> None:
        k = js_key(e.key())
        if k:
            self.setText(f"{k[0]} ({k[1]})")
        else:
            super().keyPressEvent(e)


class VariadicEdit(QWidget):
    changed = Signal()

    def __init__(self, values: list[str]):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.edits: list[QLineEdit] = []
        row = QHBoxLayout()
        add = QToolButton()
        add.setText("+")
        add.setToolTip("Add parameter")
        rem = QToolButton()
        rem.setText("−")
        rem.setToolTip("Remove last parameter")
        add.clicked.connect(lambda: self._add(""))
        rem.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        self.lay.addLayout(row)
        for v in values:
            self._add(v)

    def _add(self, v: str) -> None:
        e = QLineEdit(v)
        e.setPlaceholderText(f"Parameter {len(self.edits)}")
        self.lay.insertWidget(len(self.edits), e)
        self.edits.append(e)
        self.changed.emit()

    def _remove(self) -> None:
        if self.edits:
            self.edits.pop().deleteLater()

    def values(self) -> list[str]:
        return [e.text() for e in self.edits]


class ParamPage(QWidget):
    """The parameter form of one condition/action."""

    def __init__(self, idx: AceIndex, scope_vars: list[str] | None = None):
        super().__init__()
        self.idx = idx
        self.scope_vars = scope_vars or []
        lay = QVBoxLayout(self)
        self.title = QLabel()
        f = self.title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.15)
        self.title.setFont(f)
        lay.addWidget(self.title)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        lay.addWidget(self.desc)
        self.formw = QWidget()
        self.form = QFormLayout(self.formw)
        lay.addWidget(self.formw, 1)
        row = QHBoxLayout()
        self.expr_btn = QPushButton("Insert expression…")
        self.expr_btn.setToolTip("Pick an object's expression (like Construct 2's Expressions panel)")
        self.expr_btn.clicked.connect(self._insert_expr)
        row.addWidget(self.expr_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.help = QLabel()
        self.help.setWordWrap(True)
        self.help.setStyleSheet("color: palette(placeholder-text);")
        self.help.setMinimumHeight(36)
        lay.addWidget(self.help)
        self.editors: list[tuple[Param | None, QWidget]] = []
        self._last_line: QLineEdit | None = None

    def load(self, el: ET.Element, ace: Ace | None) -> None:
        self.el, self.ace = el, ace
        while self.form.rowCount():
            self.form.removeRow(0)
        self.editors = []
        obj, beh = el.get("type", ""), el.get("behavior")
        who = f"{obj}: {beh}" if beh else obj
        self.title.setText(f"Parameters for {who}: {ace.list_name if ace else el.get('name')}")
        self.desc.setText(ace.desc if ace and ace.desc else "")
        self.desc.setVisible(bool(ace and ace.desc))
        pels = el.findall("param")
        defs = list(ace.params) if ace else []
        i = 0
        while i < len(pels):
            pd = defs[i] if i < len(defs) else None
            if pd is not None and pd.kind == "variadic":
                w = VariadicEdit([v for p in pels[i:] for v in (p.text or "").split("{###}") if v != ""])
                self._row(pd.name.replace("{n}", "").strip() or "Parameters", w, pd)
                break
            self._row(pels[i].get("name", f"Parameter {i}"), self._editor(pd, pels[i].text or "", obj), pd)
            i += 1
        if not self.editors:
            self.form.addRow(QLabel("This has no parameters."))
        self.help.setText("")
        first = next((w for _, w in self.editors if isinstance(w, (QLineEdit, QComboBox))), None)
        if first is not None:
            first.setFocus()
            if isinstance(first, QLineEdit):
                first.selectAll()

    def _row(self, label: str, w: QWidget, pd: Param | None) -> None:
        self.form.addRow(label, w)
        self.editors.append((pd, w))
        tip = pd.desc if pd and pd.desc else ""
        w.setToolTip(tip)
        targets = [w] + (w.edits if isinstance(w, VariadicEdit) else []) + \
            ([w.lineEdit()] if isinstance(w, QComboBox) and w.isEditable() else [])
        for t in targets:
            t.installEventFilter(self)
            t.setProperty("_help", f"{label}: {tip}" if tip else label)

    def eventFilter(self, obj, ev) -> bool:
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.FocusIn:
            self.help.setText(obj.property("_help") or "")
            if isinstance(obj, QLineEdit) and not obj.isReadOnly():
                self._last_line = obj
        return False

    def _editor(self, pd: Param | None, text: str, obj: str) -> QWidget:
        idx = self.idx
        kind = pd.kind if pd else ""
        pname = ""
        if not pd:   # unknown definition: guess from typical parameter names
            pname = (self.el.findall("param")[len(self.editors)].get("name", "") if self.el is not None else "").lower()
            kind = {"object": "object", "layout": "layout", "comparison": "cmp"}.get(pname, "")
        if kind == "cmp":
            w = QComboBox()
            w.addItems(["= Equal to", "≠ Not equal to", "< Less than", "≤ Less or equal", "> Greater than", "≥ Greater or equal"])
            w.setCurrentIndex(_int(text))
            return w
        if kind == "combo" and pd and pd.options:
            w = QComboBox()
            w.addItems(pd.options)
            w.setCurrentIndex(min(_int(text), len(pd.options) - 1))
            return w
        if kind == "object":
            w = QComboBox()
            for n in idx.objects()[1:]:
                w.addItem(type_icon(idx.c2, n), n)
            w.setProperty("_by_name", True)
            w.setCurrentText(text)
            if not text and w.count():
                w.setCurrentIndex(-1)
                w.setPlaceholderText("<click to choose>")
            return w
        if kind == "layout":
            w = QComboBox()
            w.addItems([l.name for l in idx.c2.layouts()])
            w.setProperty("_by_name", True)
            w.setCurrentText(text)
            return w
        if kind in ("instancevar", "variable", "objinstvar"):
            w = QComboBox()
            w.setProperty("_by_name", True)
            if kind == "instancevar":
                w.addItems(idx.instvars_of(obj))
            elif kind == "variable":
                w.addItems(list(dict.fromkeys(self.scope_vars + [n for n, _ in idx.global_variables()])))
            else:
                w.setEditable(True)
                for o in idx.objects()[1:]:
                    w.addItems([f"{o}|{v}" for v in idx.instvars_of(o)])
            if w.findText(text) < 0 and text:
                w.addItem(text)
            w.setCurrentText(text)
            return w
        if kind == "key":
            return KeyEdit(text)
        if kind in ("layer", "animation", "group", "audio", "file"):
            w = QComboBox()
            w.setEditable(True)
            if kind == "layer":
                w.addItems([f'"{n}"' for n in idx.layer_names()])
            elif kind == "animation":
                ot = idx.c2.object_type(obj)
                if ot is None:
                    fam = idx.c2.family(obj)
                    ot = idx.c2.object_type(fam.members[0]) if fam and fam.members else None
                w.addItems([f'"{a.name}"' for a in ot.animations()] if ot else [])
            elif kind == "group":
                w.addItems([f'"{t}"' for t in idx.group_titles()])
            elif kind == "audio":
                w.addItems(idx.sound_names())
            else:
                w.addItems(idx.project_files())
            w.setCurrentText(text)
            return w
        e = QLineEdit(text)
        e.setFont(QFont("monospace"))
        return e

    def _insert_expr(self) -> None:
        d = ExpressionPicker(self, self.idx)
        if d.exec() == QDialog.Accepted and d.result_text:
            e = self._last_line or next((w for _, w in self.editors if isinstance(w, QLineEdit) and not w.isReadOnly()), None)
            if e is not None:
                e.insert(d.result_text)
                e.setFocus()

    def apply(self) -> None:
        """Write the editors back into self.el's <param> children."""
        pels = self.el.findall("param")
        i = 0
        for pd, w in self.editors:
            if isinstance(w, VariadicEdit):
                # Construct 2 keeps all of them in one <param>, separated by {###}
                for extra in pels[i + 1:]:
                    self.el.remove(extra)
                if i < len(pels):
                    pels[i].text = "{###}".join(w.values())
                else:
                    pe = ET.SubElement(self.el, "param", {"id": str(i), "name": pd.name if pd else "Parameter {n}"})
                    pe.text = "{###}".join(w.values())
                break
            if i >= len(pels):
                break
            pels[i].text = editor_text(w)
            i += 1


def editor_text(w: QWidget) -> str:
    """Option combos store the index; name combos (object, layout, variables) the text."""
    if isinstance(w, QComboBox):
        if w.isEditable() or w.property("_by_name"):
            return w.currentText()
        return str(max(0, w.currentIndex()))
    if isinstance(w, QLineEdit):
        return w.text()
    return ""


def _int(s: str) -> int:
    try:
        return max(0, int(s))
    except (TypeError, ValueError):
        return 0


# ---- the wizard ----------------------------------------------------------------------------------

class AceWizard(QDialog):
    """Add (or replace / edit) a condition or action, the Construct 2 way:
    pick the object, then the condition/action, then fill in its parameters."""

    def __init__(self, parent: QWidget, idx: AceIndex, kind: str, el: ET.Element | None = None,
                 scope_vars: list[str] | None = None, obj: str | None = None):
        super().__init__(parent)
        self.idx, self.kind = idx, kind
        self.result_el: ET.Element | None = None
        self.edit_el = el
        self.obj = obj
        self.choice: tuple[str, Ace, str] | None = None
        self.setWindowTitle(("Edit " if el is not None else "Add ") + kind)
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # page 0: objects
        p0 = QWidget()
        l0 = QVBoxLayout(p0)
        self.obj_label = QLabel(f"Double-click an object to create {_a(kind)} for it:")
        l0.addWidget(self.obj_label)
        self.obj_search = QLineEdit()
        self.obj_search.setPlaceholderText("Search objects…")
        self.obj_search.setClearButtonEnabled(True)
        self.obj_search.textChanged.connect(self._filter_objects)
        self.objs = QListWidget()
        self.objs.setViewMode(QListView.ListMode)
        self.objs.setFlow(QListView.TopToBottom)     # columns of icon + full name, like C2
        self.objs.setWrapping(True)
        self.objs.setResizeMode(QListView.Adjust)
        self.objs.setIconSize(QSize(28, 28))
        self.objs.setSpacing(3)
        self.objs.setMovement(QListView.Static)
        self.objs.itemDoubleClicked.connect(lambda _it: self._next())
        l0.addWidget(self.objs, 1)
        l0.addWidget(self.obj_search)
        self.stack.addWidget(p0)
        for n in idx.objects():
            if not idx.choices(n, kind):
                continue
            it = QListWidgetItem(type_icon(idx.c2, n, 28), n)
            it.setData(ROLE, n)
            if idx.is_family(n):
                it.setToolTip(f"Family: {n} ({', '.join(idx.c2.family(n).members)})")
            else:
                it.setToolTip(n if n == "System" else f"{n} ({idx.plugin_of(n)})")
            self.objs.addItem(it)
        if self.objs.count():
            self.objs.setCurrentRow(0)

        # page 1: conditions / actions
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        self.ace_label = QLabel()
        f = self.ace_label.font()
        f.setBold(True)
        self.ace_label.setFont(f)
        l1.addWidget(self.ace_label)
        self.ace_search = QLineEdit()
        self.ace_search.setPlaceholderText(f"Search {kind}s…")
        self.ace_search.setClearButtonEnabled(True)
        self.ace_search.textChanged.connect(self._filter_aces)
        self.aces = QTreeWidget()
        self.aces.setHeaderHidden(True)
        self.aces.setIconSize(QSize(16, 16))
        self.aces.setIndentation(14)
        self.aces.itemDoubleClicked.connect(lambda it, _c: it.data(0, ROLE) and self._next())
        self.aces.currentItemChanged.connect(self._ace_hint)
        l1.addWidget(self.aces, 1)
        l1.addWidget(self.ace_search)
        self.ace_desc = QLabel()
        self.ace_desc.setWordWrap(True)
        self.ace_desc.setMinimumHeight(40)
        l1.addWidget(self.ace_desc)
        self.stack.addWidget(p1)

        # page 2: parameters
        self.params = ParamPage(idx, scope_vars)
        self.stack.addWidget(self.params)

        row = QHBoxLayout()
        row.addStretch(1)
        self.back_btn = QPushButton("Back")
        self.next_btn = QPushButton("Next")
        self.next_btn.setDefault(True)
        cancel = QPushButton("Cancel")
        self.back_btn.clicked.connect(self._back)
        self.next_btn.clicked.connect(self._next)
        cancel.clicked.connect(self.reject)
        for b in (self.back_btn, self.next_btn, cancel):
            row.addWidget(b)
        lay.addLayout(row)

        if el is not None:          # edit: straight to the parameters
            self.obj = el.get("type", "")
            self.work = _copy(el)
            self.params.load(self.work, idx.ace(el))
            self.stack.setCurrentIndex(2)
        elif obj is not None:
            self._show_aces(obj)
        else:
            self.stack.setCurrentIndex(0)
            self.obj_search.setFocus()
        self._buttons()

    # navigation
    def _buttons(self) -> None:
        i = self.stack.currentIndex()
        self.back_btn.setEnabled(i > 0)
        self.next_btn.setText("Done" if i == 2 else "Next")

    def _back(self) -> None:
        i = self.stack.currentIndex()
        if i == 2:
            self._show_aces(self.obj or "System")
        elif i == 1:
            self.stack.setCurrentIndex(0)
            for k in range(self.objs.count()):
                if self.objs.item(k).data(ROLE) == self.obj:
                    self.objs.setCurrentRow(k)
        self._buttons()

    def _next(self) -> None:
        i = self.stack.currentIndex()
        if i == 0:
            it = self.objs.currentItem()
            if it is None or it.isHidden():
                return
            self._show_aces(it.data(ROLE))
        elif i == 1:
            it = self.aces.currentItem()
            if it is None or not it.data(0, ROLE):
                return
            cat, ace, beh = it.data(0, ROLE)
            self.choice = (cat, ace, beh)
            new = self.idx.new_element(self.kind, self.obj, ace, beh)
            if self.edit_el is not None:   # replacing: keep the sid and matching parameters
                if self.edit_el.get("sid"):
                    new.set("sid", self.edit_el.get("sid"))
                if (self.edit_el.get("id"), self.edit_el.get("type"), self.edit_el.get("behavior")) == \
                        (new.get("id"), new.get("type"), new.get("behavior")):
                    new = _copy(self.edit_el)
            if ace.list_name and "Used in this project" in (cat,) or (beh and ace.category == "Used in this project"):
                ex = self._example(ace, beh)
                if ex is not None:
                    for pe, pex in zip(new.findall("param"), ex.findall("param")):
                        pe.text = pex.text
            self.work = new
            if not ace.params:
                self.result_el = new
                self.accept()
                return
            self.params.load(new, ace if ace.category != "Used in this project" else self.idx.ace(new) or ace)
            self.stack.setCurrentIndex(2)
        else:
            self.params.apply()
            self.result_el = self.work
            self.accept()
        self._buttons()

    def _example(self, ace: Ace, beh: str) -> ET.Element | None:
        for (k, plug, bid, aid), ex in self.idx.used.items():
            if k == self.kind and aid == str(ace.id) and plug == self.idx.plugin_of(self.obj):
                return ex
        return None

    def _show_aces(self, obj: str) -> None:
        self.obj = obj
        self.ace_label.setText(f"Double-click {_a(self.kind)} for {obj}:" if obj != "System" else
                               f"Double-click a System {self.kind}:")
        self.aces.clear()
        cats: dict[str, QTreeWidgetItem] = {}
        bold = self.aces.font()
        bold.setBold(True)
        beh_icon = QIcon(behavior_pixmap(16))
        obj_icon = type_icon(self.idx.c2, obj, 16)
        cur_key = None
        if self.edit_el is not None:
            cur_key = (self.edit_el.get("behavior", ""), self.edit_el.get("id"))
        select = None
        for cat, ace, beh in self.idx.choices(obj, self.kind):
            top = cats.get(cat)
            if top is None:
                top = QTreeWidgetItem([cat])
                top.setFont(0, bold)
                top.setFlags(Qt.ItemIsEnabled)
                top.setIcon(0, beh_icon if beh else QIcon())
                self.aces.addTopLevelItem(top)
                cats[cat] = top
            it = QTreeWidgetItem([ace.list_name])
            it.setIcon(0, QIcon(glyph("trigger", 14)) if is_trigger(ace) else obj_icon)
            it.setData(0, ROLE, (cat, ace, beh))
            it.setToolTip(0, ace.desc or ace.list_name)
            top.addChild(it)
            if cur_key == (beh, str(ace.id)):
                select = it
        self.aces.expandAll()
        if select is None and self.aces.topLevelItemCount():
            t = self.aces.topLevelItem(0)
            select = t.child(0) if t.childCount() else None
        if select is not None:
            self.aces.setCurrentItem(select)
        self.ace_search.clear()
        self.stack.setCurrentIndex(1)
        self.ace_search.setFocus()
        self._buttons()

    def _ace_hint(self, it, _prev=None) -> None:
        d = it.data(0, ROLE) if it is not None else None
        self.ace_desc.setText(d[1].desc if d and d[1].desc else "")

    def _filter_objects(self, text: str) -> None:
        t = text.lower().strip()
        first = None
        for k in range(self.objs.count()):
            it = self.objs.item(k)
            hide = bool(t) and t not in it.text().lower()
            it.setHidden(hide)
            if not hide and first is None:
                first = it
        if first is not None and (self.objs.currentItem() is None or self.objs.currentItem().isHidden()):
            self.objs.setCurrentItem(first)

    def _filter_aces(self, text: str) -> None:
        t = text.lower().strip()
        first = None
        for i in range(self.aces.topLevelItemCount()):
            top = self.aces.topLevelItem(i)
            shown = 0
            for j in range(top.childCount()):
                c = top.child(j)
                hide = bool(t) and t not in c.text(0).lower() and t not in top.text(0).lower()
                c.setHidden(hide)
                if not hide:
                    shown += 1
                    first = first or c
            top.setHidden(shown == 0)
        cur = self.aces.currentItem()
        if first is not None and (cur is None or cur.isHidden() or not cur.data(0, ROLE)):
            self.aces.setCurrentItem(first)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.stack.currentIndex() < 2:
            self._next()
            return
        if e.key() in (Qt.Key_Down, Qt.Key_Up) and self.stack.currentIndex() == 1 and self.ace_search.hasFocus():
            self.aces.setFocus()
        super().keyPressEvent(e)


def _a(word: str) -> str:
    return ("an " if word[:1] in "aeiou" else "a ") + word


def _copy(el: ET.Element) -> ET.Element:
    import copy
    return copy.deepcopy(el)


# ---- expressions ---------------------------------------------------------------------------------

class ExpressionPicker(QDialog):
    def __init__(self, parent: QWidget, idx: AceIndex):
        super().__init__(parent)
        self.idx = idx
        self.result_text = ""
        self.setWindowTitle("Insert expression")
        self.resize(720, 480)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Double-click an object, then double-click an expression to insert it:"))
        row = QHBoxLayout()
        self.objs = QListWidget()
        self.objs.setIconSize(QSize(20, 20))
        for n in idx.objects():
            it = QListWidgetItem(type_icon(idx.c2, n, 20), n)
            it.setData(ROLE, n)
            self.objs.addItem(it)
        self.exps = QTreeWidget()
        self.exps.setHeaderHidden(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.textChanged.connect(self._fill)
        row.addWidget(self.objs, 1)
        col = QVBoxLayout()
        col.addWidget(self.exps, 1)
        col.addWidget(self.search)
        row.addLayout(col, 2)
        lay.addLayout(row, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.objs.currentItemChanged.connect(lambda *_: self._fill())
        self.exps.itemDoubleClicked.connect(lambda *_: self._ok())
        self.exps.currentItemChanged.connect(lambda it, _p: self.hint.setText(it.data(0, ROLE + 1) or "") if it else None)
        self.objs.setCurrentRow(0)

    def _fill(self, *_):
        self.exps.clear()
        it = self.objs.currentItem()
        if it is None:
            return
        t = self.search.text().lower()
        cats: dict[str, QTreeWidgetItem] = {}
        for cat, text, desc in self.idx.expressions(it.data(ROLE)):
            if t and t not in text.lower():
                continue
            top = cats.get(cat)
            if top is None:
                top = cats[cat] = QTreeWidgetItem([cat])
                top.setFlags(Qt.ItemIsEnabled)
                f = top.font(0)
                f.setBold(True)
                top.setFont(0, f)
                self.exps.addTopLevelItem(top)
            c = QTreeWidgetItem([text])
            c.setData(0, ROLE, text)
            c.setData(0, ROLE + 1, desc)
            top.addChild(c)
        self.exps.expandAll()

    def _ok(self) -> None:
        it = self.exps.currentItem()
        if it is not None and it.data(0, ROLE):
            self.result_text = it.data(0, ROLE)
            self.accept()


# ---- small dialogs ---------------------------------------------------------------------------------

class VariableDialog(QDialog):
    def __init__(self, parent: QWidget, el: ET.Element | None, is_global: bool, existing: set[str]):
        super().__init__(parent)
        self.setWindowTitle(("Edit " if el is not None else "New ") + ("global" if is_global else "local") + " variable")
        self.existing = existing
        self.orig_name = el.get("name") if el is not None else None
        form = QFormLayout(self)
        self.name = QLineEdit(el.get("name", "") if el is not None else "")
        self.type = QComboBox()
        self.type.addItems(["Number", "Text"])
        t = (el.get("type", "number") if el is not None else "number")
        self.type.setCurrentIndex({"number": 0, "text": 1}.get(t, 0))
        self.value = QLineEdit(el.text or "" if el is not None else "0")
        self.desc = QLineEdit(el.get("comment", "") if el is not None else "")
        self.static = QCheckBox("Static (keeps its value between events)")
        self.static.setChecked(el is not None and el.get("static") == "1")
        self.static.setVisible(not is_global)
        self.const = QCheckBox("Constant (read-only)")
        self.const.setChecked(el is not None and el.get("constant") == "1")
        form.addRow("Name", self.name)
        form.addRow("Type", self.type)
        form.addRow("Initial value", self.value)
        form.addRow("Description", self.desc)
        form.addRow("", self.static)
        form.addRow("", self.const)
        self.err = QLabel()
        self.err.setStyleSheet("color: #e06c6c;")
        form.addRow(self.err)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.type.currentIndexChanged.connect(self._type_changed)
        if el is None:
            self.name.setText(self._free("Variable"))
        self.name.selectAll()

    def _free(self, base: str) -> str:
        n = 1
        while f"{base}{n}" in self.existing:
            n += 1
        return f"{base}{n}"

    def _type_changed(self, i: int) -> None:
        if i == 0 and not _is_number(self.value.text()):
            self.value.setText("0")
        elif i == 2 and self.value.text() not in ("true", "false"):
            self.value.setText("false")

    def _ok(self) -> None:
        n = self.name.text().strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n):
            self.err.setText("Use letters, digits and underscores; start with a letter.")
            return
        if n != self.orig_name and n in self.existing:
            self.err.setText("A variable with that name already exists.")
            return
        if self.type.currentIndex() == 0 and not _is_number(self.value.text()):
            self.err.setText("The initial value must be a number.")
            return
        self.accept()

    def apply(self, el: ET.Element, sid: str | None) -> ET.Element:
        """Fill `el` (a <variable>) with the dialog values, keeping C2's attribute set."""
        el.set("name", self.name.text().strip())
        el.set("type", ["number", "text", "boolean"][self.type.currentIndex()])
        el.set("constant", "1" if self.const.isChecked() else "0")
        el.set("static", "1" if self.static.isChecked() else "0")
        if self.desc.text() or "comment" in el.attrib:
            el.set("comment", self.desc.text())
        if sid and "sid" not in el.attrib:
            el.set("sid", sid)
        el.text = self.value.text()
        return el


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


class GroupDialog(QDialog):
    def __init__(self, parent: QWidget, el: ET.Element | None):
        super().__init__(parent)
        self.setWindowTitle("Edit group" if el is not None else "Add group")
        form = QFormLayout(self)
        self.title = QLineEdit(el.get("title", "") if el is not None else "New group")
        self.desc = QLineEdit(el.get("description", "") if el is not None else "")
        self.active = QCheckBox("Active on start")
        self.active.setChecked(el is None or el.get("inactive") != "1")
        form.addRow("Name", self.title)
        form.addRow("Description", self.desc)
        form.addRow("", self.active)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(lambda: self.title.text().strip() and self.accept())
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.title.selectAll()


class CommentDialog(QDialog):
    def __init__(self, parent: QWidget, text: str):
        super().__init__(parent)
        self.setWindowTitle("Comment")
        self.resize(480, 220)
        lay = QVBoxLayout(self)
        self.edit = QPlainTextEdit(text)
        lay.addWidget(self.edit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.edit.setFocus()
        self.edit.selectAll()

    def text(self) -> str:
        return self.edit.toPlainText()
