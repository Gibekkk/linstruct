"""Dialogs for editing a project's structure: insert object, instance variables, behaviors,
families and the sprite animation editor. Every change goes through `do_edit` (one undo step)."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QIcon, QImage, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QSpinBox,
                               QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..model import edit as E
from ..model.c2 import fmt_num
from . import icons
from .context import Context, run_edit

ROLE = Qt.UserRole
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)"


# ---- running edits -----------------------------------------------------------------------------

def do_edit(ctx: Context, parent: QWidget | None, label: str, fn):
    """Run fn as one undoable edit; shows the problem and returns None when it fails."""
    try:
        return run_edit(ctx, label, fn)
    except E.EditError as e:
        QMessageBox.warning(parent, "Linstruct", str(e))
    except Exception as e:  # never leave the user with a half-made change: run_edit rolled it back
        QMessageBox.critical(parent, "Linstruct", f"{label} failed:\n{type(e).__name__}: {e}")
    return None


def ask_text(parent: QWidget | None, title: str, label: str, text: str = "") -> str | None:
    t, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, text)
    t = t.strip()
    return t if ok and t else None


def read_image(path: str) -> bytes | None:
    """Image file as PNG bytes (other formats are converted, like Construct 2 does)."""
    data = Path(path).read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data
    img = QImage.fromData(data)
    if img.isNull():
        return None
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba.data())


def pick_images(parent: QWidget, many: bool = False) -> list[bytes]:
    if many:
        paths, _ = QFileDialog.getOpenFileNames(parent, "Choose images", str(Path.home()), IMAGE_FILTER)
    else:
        p, _ = QFileDialog.getOpenFileName(parent, "Choose an image", str(Path.home()), IMAGE_FILTER)
        paths = [p] if p else []
    out = []
    for p in sorted(paths):
        d = read_image(p)
        if d is None:
            QMessageBox.warning(parent, "Linstruct", f"{Path(p).name} is not an image Linstruct can read.")
            continue
        out.append(d)
    return out


def _buttons(*specs) -> tuple[QHBoxLayout, list[QPushButton]]:
    row = QHBoxLayout()
    out = []
    for text, fn in specs:
        if text is None:
            row.addStretch(1)
            continue
        b = QPushButton(text)
        b.clicked.connect(fn)
        row.addWidget(b)
        out.append(b)
    return row, out


# ---- insert new object -------------------------------------------------------------------------

FALLBACK_PLUGINS = [("General", "Sprite", "Sprite"), ("General", "Text", "Text"),
                    ("General", "TiledBg", "Tiled Background"), ("Input", "Keyboard", "Keyboard"),
                    ("Input", "Mouse", "Mouse"), ("Input", "Touch", "Touch"), ("Media", "Audio", "Audio"),
                    ("General", "Function", "Function"), ("Web", "Browser", "Browser"),
                    ("Data & Storage", "Arr", "Array"), ("Data & Storage", "Dictionary", "Dictionary"),
                    ("Data & Storage", "WebStorage", "WebStorage")]
CATEGORY_ORDER = ["General", "Input", "Media", "Web", "Data & Storage", "Form controls", "Monetisation",
                  "Platform specific"]


class AddonChooser(QWidget):
    """Search box + category tree of plugins or behaviors, with their icons."""
    chosen = Signal(str)          # double-click / Enter
    current = Signal(str)

    def __init__(self, ctx: Context, kind: str, disabled: dict[str, str] | None = None):
        super().__init__()
        self.ctx, self.kind, self.disabled = ctx, kind, disabled or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(24, 24))
        self.tree.itemDoubleClicked.connect(self._dbl)
        self.tree.currentItemChanged.connect(lambda it, _p: self.current.emit(it.data(0, ROLE) or "") if it else None)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setMinimumHeight(40)
        self.current.connect(self._describe)
        lay.addWidget(self.search)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.desc)
        self._fill()
        self.search.setFocus()

    def entries(self) -> list[tuple[str, str, str, str]]:
        """(category, id, display name, description)"""
        cat = self.ctx.catalog
        if not cat:
            if self.kind == "plugin":
                return [(c, i, n, "") for c, i, n in FALLBACK_PLUGINS]
            return [("Movements", b, b, "") for b in ("Platform", "8Direction", "Bullet", "Solid", "Sin", "Fade")]
        store = cat.plugins if self.kind == "plugin" else cat.behaviors
        out = []
        from ..model.aces import flags_value
        for a in store.values():
            s = a.settings
            if (flags_value(s.get("flags")) or 0) & 4096:      # deprecated
                continue
            out.append((s.get("category", "General") or "General", a.id, s.get("name", a.id),
                        s.get("description", "")))
        return out

    def _fill(self) -> None:
        q = self.search.text().strip().lower()
        self.tree.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        ents = sorted(self.entries(), key=lambda e: (CATEGORY_ORDER.index(e[0]) if e[0] in CATEGORY_ORDER else 99,
                                                     e[0], e[2].lower()))
        first = None
        for category, aid, name, desc in ents:
            if q and q not in name.lower() and q not in aid.lower() and q not in desc.lower():
                continue
            g = groups.get(category)
            if g is None:
                g = groups[category] = QTreeWidgetItem([category])
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                g.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(g)
            it = QTreeWidgetItem([name])
            pm = icons.addon_pixmap(self.kind, aid, 24)
            if pm is None:
                pm = icons.behavior_pixmap(24) if self.kind == "behavior" else icons.badge(name[:1].upper(), "#56606b", 24)
            it.setIcon(0, QIcon(pm))
            it.setData(0, ROLE, aid)
            it.setToolTip(0, desc)
            if aid in self.disabled:
                it.setFlags(Qt.NoItemFlags)
                it.setToolTip(0, self.disabled[aid])
            g.addChild(it)
            if aid not in self.disabled and (first is None or aid == "Sprite"):
                first = it
        self.tree.expandAll()
        if first is not None:
            self.tree.setCurrentItem(first)

    def _describe(self, aid: str) -> None:
        d = next((e for e in self.entries() if e[1] == aid), None)
        self.desc.setText(f"<b>{d[2]}</b><br>{d[3]}" if d else "")

    def _dbl(self, it: QTreeWidgetItem, _c: int) -> None:
        if it.data(0, ROLE) and it.flags() & Qt.ItemIsEnabled:
            self.chosen.emit(it.data(0, ROLE))

    def selected(self) -> str | None:
        it = self.tree.currentItem()
        return it.data(0, ROLE) if it is not None and it.flags() & Qt.ItemIsEnabled else None


class InsertObjectDialog(QDialog):
    def __init__(self, ctx: Context, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Insert new object")
        self.resize(460, 600)
        self.ctx = ctx
        c2, cat = ctx.c2, ctx.catalog
        taken = {}
        for t in c2.object_types():
            if E.is_singleglobal(cat, t.plugin):
                taken[t.plugin] = f"Already in the project as '{t.name}' (only one is allowed)"
        self.chooser = AddonChooser(ctx, "plugin", taken)
        self.name = QLineEdit()
        self._auto_name = True
        self.name.textEdited.connect(lambda _t: setattr(self, "_auto_name", False))
        self.image_btn = QPushButton("Choose image… (optional)")
        self.image_btn.clicked.connect(self._pick_image)
        self.image: bytes | None = None
        self.chooser.current.connect(self._changed)
        self.chooser.chosen.connect(lambda _a: self.accept())
        form = QFormLayout()
        form.addRow("Name:", self.name)
        form.addRow("Image:", self.image_btn)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Insert")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Double-click an object to insert it:"))
        lay.addWidget(self.chooser, 1)
        lay.addLayout(form)
        lay.addWidget(bb)
        self._changed(self.chooser.selected() or "")

    def _changed(self, aid: str) -> None:
        if not aid:
            return
        cat = self.ctx.catalog
        if self._auto_name:
            a = cat.plugins.get(aid) if cat else None
            base = "".join(ch for ch in (a.settings.get("name", aid) if a else aid) if ch.isalnum() or ch == "_")
            self.name.setText(E.unique_name(E.type_names(self.ctx.c2), base or "Object"))
        has_image = E.uses_animations(cat, aid) or E.uses_texture(cat, aid)
        self.image_btn.setEnabled(has_image)

    def _pick_image(self) -> None:
        imgs = pick_images(self)
        if imgs:
            self.image = imgs[0]
            w, h = E.png_size(self.image)
            self.image_btn.setText(f"Image chosen ({w}×{h})")

    def accept(self) -> None:
        if not self.chooser.selected():
            return
        super().accept()

    def result_values(self) -> tuple[str, str, bytes | None]:
        aid = self.chooser.selected()
        cat = self.ctx.catalog
        img = self.image if (E.uses_animations(cat, aid) or E.uses_texture(cat, aid)) else None
        return aid, self.name.text().strip(), img


# ---- instance variables -------------------------------------------------------------------------

class VariableDialog(QDialog):
    def __init__(self, parent, title: str, name="", vtype="number", initial="0", comment="", lock_type=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.name = QLineEdit(name)
        self.type = QComboBox()
        self.type.addItems(["number", "string", "boolean"])
        self.type.setCurrentText(vtype)
        self.type.setEnabled(not lock_type)
        self.initial = QLineEdit(initial)
        self.bool_initial = QComboBox()
        self.bool_initial.addItems(["false", "true"])
        self.bool_initial.setCurrentText(initial if initial in ("true", "false") else "false")
        self.comment = QLineEdit(comment)
        form = QFormLayout(self)
        form.addRow("Name:", self.name)
        form.addRow("Type:", self.type)
        form.addRow("Initial value:", self.initial)
        form.addRow("", self.bool_initial)
        form.addRow("Description:", self.comment)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.type.currentTextChanged.connect(self._type)
        self._type(self.type.currentText())

    def _type(self, t: str) -> None:
        self.initial.setVisible(t != "boolean")
        self.bool_initial.setVisible(t == "boolean")
        if t == "number" and not self._is_num(self.initial.text()):
            self.initial.setText("0")

    @staticmethod
    def _is_num(s: str) -> bool:
        try:
            float(s)
            return True
        except ValueError:
            return False

    def values(self) -> tuple[str, str, str, str]:
        t = self.type.currentText()
        init = self.bool_initial.currentText() if t == "boolean" else self.initial.text()
        return self.name.text().strip(), t, init, self.comment.text().strip()


def _first_value(c2, owner_el, name: str, vtype: str) -> str:
    for _, inst, _ in E._owner_instances(c2, owner_el):
        ive = inst.find("instance-variables")
        v = ive.find(name) if ive is not None else None
        if v is not None:
            return v.text or ""
    hint = E._initials(c2).get((owner_el.get("name", "").lower(), name.lower()))
    return hint if hint is not None else E._var_default(vtype)


class InstanceVariablesDialog(QDialog):
    def __init__(self, ctx: Context, owner: str, parent=None):
        super().__init__(parent)
        self.ctx, self.owner = ctx, owner
        self.setWindowTitle(f"{owner}: instance variables")
        self.resize(620, 360)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Name", "Type", "Initial value", "Description"])
        self.list.setRootIsDecorated(False)
        self.list.itemDoubleClicked.connect(lambda it, _c: self._edit())
        row, _ = _buttons(("Add…", self._add), ("Edit…", self._edit), ("Delete", self._delete),
                          ("Move up", lambda: self._move(-1)), ("Move down", lambda: self._move(1)),
                          (None, None), ("Close", self.accept))
        lay = QVBoxLayout(self)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        lay.addWidget(self.list, 1)
        lay.addLayout(row)
        ctx.changed.connect(self._changed)
        self.refresh()

    def _changed(self, rel: str) -> None:
        if self.isVisible() and rel in ("", self.ctx.proj.caproj_name):
            QTimer.singleShot(0, self.refresh)

    def refresh(self) -> None:
        c2 = self.ctx.c2
        t = E.type_el(c2, self.owner)
        cur = self.list.currentItem().data(0, ROLE) if self.list.currentItem() else None
        self.list.clear()
        if t is None:
            self.close()
            return
        inherited = []
        if not E.is_family(t):
            for f in E.families_of(c2, self.owner):
                for v in f.iter("instance-variable"):
                    inherited.append((f.get("name"), v))
        self.note.setText("Instance variables are numbers, text or true/false values that every instance "
                          f"of {self.owner} has its own copy of." +
                          (f"  Greyed rows come from families ({', '.join(sorted({f for f, _ in inherited}))})."
                           if inherited else ""))
        for fam, v in inherited:
            it = QTreeWidgetItem([v.get("name", ""), v.get("type", ""), "", f"(from {fam}) {v.get('comment', '')}"])
            it.setFlags(Qt.ItemIsEnabled)
            it.setForeground(0, self.palette().brush(self.palette().ColorGroup.Disabled, self.palette().ColorRole.Text))
            self.list.addTopLevelItem(it)
        ive = t.find("instance-variables")
        for v in (ive if ive is not None else []):
            n, vt = v.get("name", ""), v.get("type", "number")
            it = QTreeWidgetItem([n, vt, _first_value(c2, t, n, vt), v.get("comment", "")])
            it.setData(0, ROLE, n)
            self.list.addTopLevelItem(it)
            if n == cur:
                self.list.setCurrentItem(it)
        for i in range(4):
            self.list.resizeColumnToContents(i)

    def _sel(self) -> str | None:
        it = self.list.currentItem()
        return it.data(0, ROLE) if it is not None else None

    def _add(self) -> None:
        d = VariableDialog(self, "Add instance variable",
                           name=E.unique_name(E._all_var_names(self.ctx.c2, E.type_el(self.ctx.c2, self.owner)),
                                              "Variable1"))
        if d.exec():
            n, t, init, com = d.values()
            do_edit(self.ctx, self, "Add instance variable",
                    lambda: E.add_instance_variable(self.ctx.c2, self.owner, n, t, init, com))
            self.refresh()

    def _edit(self) -> None:
        n = self._sel()
        if not n:
            return
        it = self.list.currentItem()
        d = VariableDialog(self, "Edit instance variable", n, it.text(1), it.text(2), it.text(3))
        if d.exec():
            nn, t, init, com = d.values()
            do_edit(self.ctx, self, "Edit instance variable",
                    lambda: E.edit_instance_variable(self.ctx.c2, self.ctx.catalog, self.owner, n, new_name=nn,
                                                     vtype=t, initial=init, comment=com,
                                                     apply_initial=init != it.text(2) or t != it.text(1)))
            self.refresh()

    def _delete(self) -> None:
        n = self._sel()
        if not n:
            return
        if QMessageBox.question(self, "Delete instance variable",
                                f"Delete '{n}'? Conditions and actions that use it are deleted too.") != QMessageBox.Yes:
            return
        do_edit(self.ctx, self, "Delete instance variable",
                lambda: E.delete_instance_variable(self.ctx.c2, self.ctx.catalog, self.owner, n))
        self.refresh()

    def _move(self, d: int) -> None:
        n = self._sel()
        if n:
            do_edit(self.ctx, self, "Reorder instance variables",
                    lambda: E.move_instance_variable(self.ctx.c2, self.owner, n, d))
            self.refresh()


# ---- behaviors ------------------------------------------------------------------------------------

class AddBehaviorDialog(QDialog):
    def __init__(self, ctx: Context, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add behavior")
        self.resize(420, 540)
        self.chooser = AddonChooser(ctx, "behavior")
        self.chooser.chosen.connect(lambda _a: self.accept())
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Add")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.chooser, 1)
        lay.addWidget(bb)

    def selected(self) -> str | None:
        return self.chooser.selected()


class BehaviorsDialog(QDialog):
    def __init__(self, ctx: Context, owner: str, parent=None):
        super().__init__(parent)
        self.ctx, self.owner = ctx, owner
        self.setWindowTitle(f"{owner}: behaviors")
        self.resize(460, 340)
        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        self.list.itemDoubleClicked.connect(lambda _it: self._rename())
        row, _ = _buttons(("Add…", self._add), ("Rename…", self._rename), ("Delete", self._delete),
                          ("Move up", lambda: self._move(-1)), ("Move down", lambda: self._move(1)),
                          (None, None), ("Close", self.accept))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Behaviors add ready-made abilities (movement, solidity, …). Their settings are "
                             "in each instance's properties."))
        lay.addWidget(self.list, 1)
        lay.addLayout(row)
        ctx.changed.connect(lambda rel: self.isVisible() and rel in ("", ctx.proj.caproj_name)
                            and QTimer.singleShot(0, self.refresh))
        self.refresh()

    def refresh(self) -> None:
        c2 = self.ctx.c2
        t = E.type_el(c2, self.owner)
        if t is None:
            self.close()
            return
        cur = self.list.currentItem().data(ROLE) if self.list.currentItem() else None
        self.list.clear()
        if not E.is_family(t):
            for f in E.families_of(c2, self.owner):
                for bt in f.iter("behavior-type"):
                    b = bt.find("behavior")
                    it = QListWidgetItem(QIcon(icons.behavior_pixmap(24, b.get("id", "") if b is not None else "")),
                                         f"{bt.get('name')}   (from family {f.get('name')})")
                    it.setFlags(Qt.ItemIsEnabled)
                    self.list.addItem(it)
        bs = t.find("behaviors")
        for bt in (bs if bs is not None else []):
            b = bt.find("behavior")
            bid = b.get("id", "") if b is not None else ""
            a = self.ctx.catalog.behaviors.get(bid) if self.ctx.catalog else None
            it = QListWidgetItem(QIcon(icons.behavior_pixmap(24, bid)),
                                 f"{bt.get('name')}   ({a.settings.get('name', bid) if a else bid})")
            it.setData(ROLE, bt.get("name"))
            self.list.addItem(it)
            if bt.get("name") == cur:
                self.list.setCurrentItem(it)

    def _sel(self) -> str | None:
        it = self.list.currentItem()
        return it.data(ROLE) if it is not None else None

    def _add(self) -> None:
        d = AddBehaviorDialog(self.ctx, self)
        if d.exec() and d.selected():
            bid = d.selected()
            do_edit(self.ctx, self, "Add behavior", lambda: E.add_behavior(self.ctx.c2, self.ctx.catalog, self.owner, bid))
            self.refresh()

    def _rename(self) -> None:
        n = self._sel()
        if not n:
            return
        new = ask_text(self, "Rename behavior", "New name:", n)
        if new and new != n:
            do_edit(self.ctx, self, "Rename behavior",
                    lambda: E.rename_behavior(self.ctx.c2, self.ctx.catalog, self.owner, n, new))
            self.refresh()

    def _delete(self) -> None:
        n = self._sel()
        if not n:
            return
        if QMessageBox.question(self, "Delete behavior",
                                f"Delete '{n}'? Conditions and actions that use it are deleted too.") != QMessageBox.Yes:
            return
        do_edit(self.ctx, self, "Delete behavior", lambda: E.delete_behavior(self.ctx.c2, self.ctx.catalog, self.owner, n))
        self.refresh()

    def _move(self, d: int) -> None:
        n = self._sel()
        if n:
            do_edit(self.ctx, self, "Reorder behaviors", lambda: E.move_behavior(self.ctx.c2, self.owner, n, d))
            self.refresh()


# ---- families -----------------------------------------------------------------------------------------

class FamilyDialog(QDialog):
    """Create a family, or edit the members of one."""

    def __init__(self, ctx: Context, family: str | None = None, members: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.ctx, self.family = ctx, family
        c2 = ctx.c2
        self.setWindowTitle(f"Edit family '{family}'" if family else "New family")
        self.resize(420, 520)
        self.name = QLineEdit(family or E.unique_name(E.type_names(c2), "Family1"))
        self.name.setEnabled(family is None)
        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        fam = c2.family(family) if family else None
        current = set(fam.members) if fam else set(members or [])
        self.plugin = fam.plugin if fam else None
        for t in sorted(c2.object_types(), key=lambda o: o.name.lower()):
            it = QListWidgetItem(icons.type_icon(c2, t.name, 24), f"{t.name}   ({t.plugin})")
            it.setData(ROLE, (t.name, t.plugin))
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if t.name in current else Qt.Unchecked)
            self.list.addItem(it)
        self.list.itemChanged.connect(lambda _it: self._filter())
        self._filter()
        form = QFormLayout()
        form.addRow("Name:", self.name)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(QLabel("Members (a family's objects must all be the same kind of object):"))
        lay.addWidget(self.list, 1)
        lay.addWidget(bb)

    def _filter(self) -> None:
        checked = [self.list.item(i).data(ROLE)[1] for i in range(self.list.count())
                   if self.list.item(i).checkState() == Qt.Checked]
        plugin = checked[0] if checked else self.plugin if self.family else None
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            it = self.list.item(i)
            ok = plugin is None or it.data(ROLE)[1] == plugin
            it.setFlags((Qt.ItemIsEnabled | Qt.ItemIsUserCheckable) if ok else Qt.NoItemFlags)
            it.setHidden(not ok and it.checkState() != Qt.Checked)
        self.list.blockSignals(False)

    def members(self) -> list[str]:
        return [self.list.item(i).data(ROLE)[0] for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def accept(self) -> None:
        m = self.members()
        if not m:
            QMessageBox.warning(self, "Linstruct", "Tick at least one object.")
            return
        if self.family:
            r = do_edit(self.ctx, self, "Edit family members",
                        lambda: E.set_family_members(self.ctx.c2, self.ctx.catalog, self.family, m) or True)
        else:
            name = self.name.text().strip()
            r = do_edit(self.ctx, self, "New family", lambda: E.new_family(self.ctx.c2, self.ctx.catalog, name, m))
        if r:
            super().accept()


# ---- effects ------------------------------------------------------------------------------------------

class AddEffectDialog(QDialog):
    def __init__(self, ctx: Context, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add effect")
        self.resize(420, 520)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemDoubleClicked.connect(lambda it, _c: it.data(0, ROLE) and self.accept())
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setMinimumHeight(40)
        self.effects = getattr(ctx.catalog, "effects", {}) or {}
        self.search.textChanged.connect(self._fill)
        self.tree.currentItemChanged.connect(self._describe)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Add")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.search)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.desc)
        lay.addWidget(bb)
        self._fill()

    def _fill(self) -> None:
        q = self.search.text().strip().lower()
        self.tree.clear()
        groups = {}
        for e in sorted(self.effects.values(), key=lambda e: (e.category.lower(), e.name.lower())):
            if q and q not in e.name.lower() and q not in e.desc.lower():
                continue
            g = groups.get(e.category)
            if g is None:
                g = groups[e.category] = QTreeWidgetItem([e.category])
                g.setFlags(Qt.ItemIsEnabled)
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                self.tree.addTopLevelItem(g)
            it = QTreeWidgetItem([e.name])
            it.setData(0, ROLE, e.id)
            it.setToolTip(0, e.desc)
            g.addChild(it)
        self.tree.expandAll()

    def _describe(self, it, _p) -> None:
        e = self.effects.get(it.data(0, ROLE)) if it is not None and it.data(0, ROLE) else None
        if e is None:
            self.desc.setText("")
            return
        ps = ", ".join(f"{p.name} ({fmt_num(p.initial)}{'%' if p.type == 'percent' else ''})" for p in e.params)
        self.desc.setText(f"<b>{e.name}</b><br>{e.desc}" + (f"<br><i>Parameters: {ps}</i>" if ps else ""))

    def selected(self) -> str | None:
        it = self.tree.currentItem()
        return it.data(0, ROLE) if it is not None else None


class EffectsDialog(QDialog):
    """Effects of an object type / family (name), a layer (("layer", layout, layer)) or a layout
    (("layout", layout)).  Layer and layout effect parameters are edited here; object effect
    parameters are per instance, in the Properties bar."""

    def __init__(self, ctx: Context, owner, parent=None):
        super().__init__(parent)
        self.ctx, self.owner = ctx, owner
        self.per_instance = not isinstance(owner, tuple)
        label = owner if self.per_instance else (f"Layer {owner[2]}" if owner[0] == "layer" else f"Layout {owner[1]}")
        self.setWindowTitle(f"{label}: effects")
        self.resize(560, 380)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _it: self._rename())
        self.list.currentItemChanged.connect(lambda *_: self._show_params())
        row, _ = _buttons(("Add…", self._add), ("Rename…", self._rename), ("Delete", self._delete),
                          ("Move up", lambda: self._move(-1)), ("Move down", lambda: self._move(1)),
                          (None, None), ("Close", self.accept))
        lay = QVBoxLayout(self)
        n = len(getattr(ctx.catalog, "effects", {}) or {})
        where = ("every instance; set each instance's parameters in the Properties bar" if self.per_instance
                 else "the whole layer" if owner[0] == "layer" else "the whole layout")
        info = QLabel(f"Effects are WebGL shaders drawn on {where}, in this order. "
                      "Change parameters while the game runs with the 'Set effect parameter' actions." +
                      ("" if n else "<br><b>No effects were found in your Construct 2 folder (effects/).</b>"))
        info.setWordWrap(True)
        lay.addWidget(info)
        mid = QHBoxLayout()
        mid.addWidget(self.list, 1)
        self.params_box = QWidget()
        self.params = QFormLayout(self.params_box)
        if not self.per_instance:
            mid.addWidget(self.params_box, 1)
        lay.addLayout(mid, 1)
        lay.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        try:
            E._fx_owner(self.ctx.c2, self.owner)
        except E.EditError:
            self.close()
            return
        cur = self.list.currentItem().data(ROLE) if self.list.currentItem() else None
        self.list.blockSignals(True)
        self.list.clear()
        effects = getattr(self.ctx.catalog, "effects", {}) or {}
        for name in E.effect_names(self.ctx.c2, self.owner):
            eid = E.effect_id(self.ctx.c2, self.owner, name)
            d = effects.get(eid)
            it = QListWidgetItem(f"{name}   ({d.name if d else eid})")
            it.setData(ROLE, name)
            if d is None:
                it.setToolTip("This effect is not in your Construct 2 folder; it is kept but can't be previewed.")
            self.list.addItem(it)
            if name == cur:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._show_params()

    def _show_params(self) -> None:
        if self.per_instance:
            return
        while self.params.rowCount():
            self.params.removeRow(0)
        n = self._sel()
        if not n:
            return
        try:
            ps = E.effect_params(self.ctx.c2, self.ctx.catalog, self.owner, n)
        except E.EditError:
            return
        if not ps:
            self.params.addRow(QLabel("No parameters."))
        for uniform, pname, ptype, value, desc in ps:
            pct = ptype == "percent"
            sp = QDoubleSpinBox()
            sp.setRange(-1e9, 1e9)
            sp.setDecimals(4)
            sp.setValue(value * 100 if pct else value)
            sp.setSuffix(" %" if pct else "")
            sp.setToolTip(desc)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda v, u=uniform, pct=pct, n=n: self._set_param(n, u, v / 100 if pct else v))
            self.params.addRow(pname, sp)

    def _set_param(self, name: str, uniform: str, value: float) -> None:
        do_edit(self.ctx, self, "Set effect parameter",
                lambda: E.set_effect_param(self.ctx.c2, self.ctx.catalog, self.owner, name, uniform, value))

    def _sel(self):
        it = self.list.currentItem()
        return it.data(ROLE) if it is not None else None

    def _add(self) -> None:
        d = AddEffectDialog(self.ctx, self)
        if d.exec() and d.selected():
            eid = d.selected()
            do_edit(self.ctx, self, "Add effect", lambda: E.add_effect(self.ctx.c2, self.ctx.catalog, self.owner, eid))
            self.refresh()

    def _rename(self) -> None:
        n = self._sel()
        new = ask_text(self, "Rename effect", "New name:", n or "") if n else None
        if n and new and new != n:
            do_edit(self.ctx, self, "Rename effect", lambda: E.rename_effect(self.ctx.c2, self.owner, n, new))
            self.refresh()

    def _delete(self) -> None:
        n = self._sel()
        if n:
            do_edit(self.ctx, self, "Delete effect", lambda: E.delete_effect(self.ctx.c2, self.owner, n))
            self.refresh()

    def _move(self, d: int) -> None:
        n = self._sel()
        if n:
            do_edit(self.ctx, self, "Reorder effects", lambda: E.move_effect(self.ctx.c2, self.owner, n, d))
            self.refresh()


# ---- containers -----------------------------------------------------------------------------------------

class ContainerDialog(QDialog):
    """Pick the objects that are created, picked and destroyed together with this one."""

    def __init__(self, ctx: Context, name: str, parent=None):
        super().__init__(parent)
        self.ctx, self.name = ctx, name
        c2 = ctx.c2
        self.setWindowTitle(f"Container: {name}")
        self.resize(420, 520)
        current = {n.lower() for n in E.container_of(c2, name)}
        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        for t in sorted(c2.object_types(), key=lambda o: o.name.lower()):
            if t.name.lower() == name.lower():
                continue
            other = E.container_of(c2, t.name)
            label = f"{t.name}   ({t.plugin})"
            if other and t.name.lower() not in current:
                label += f"  — now with {', '.join(o for o in other if o != t.name)}"
            it = QListWidgetItem(icons.type_icon(c2, t.name, 24), label)
            it.setData(ROLE, t.name)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if t.name.lower() in current else Qt.Unchecked)
            self.list.addItem(it)
        info = QLabel(f"Objects in a container with <b>{name}</b> are always created and destroyed with it, and "
                      "picking one picks the others. An object can only be in one container. Untick everything to "
                      "remove the container.")
        info.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(info)
        lay.addWidget(self.list, 1)
        lay.addWidget(bb)

    def members(self) -> list[str]:
        return [self.list.item(i).data(ROLE) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def accept(self) -> None:
        m = self.members()
        if do_edit(self.ctx, self, "Edit container", lambda: E.set_container(self.ctx.c2, self.name, m) or True):
            super().accept()


# ---- external image editing -------------------------------------------------------------------------------

class ExternalEdits:
    """Open project images in the desktop's image editor and take changes back when it saves."""

    def __init__(self, ctx: Context, parent: QWidget):
        self.ctx, self.parent = ctx, parent
        self.dir = Path(tempfile.mkdtemp(prefix="linstruct-edit-"))
        self.watch = QFileSystemWatcher()
        self.watch.fileChanged.connect(self._changed)
        self.jobs: dict[str, tuple[str, object]] = {}     # temp file -> (label, apply(bytes))
        self._timers: dict[str, QTimer] = {}

    def open(self, name: str, data: bytes, label: str, apply) -> None:
        f = self.dir / name.replace("/", "_")
        f.write_bytes(data)
        self.jobs[str(f)] = (label, apply)
        if str(f) not in self.watch.files():
            self.watch.addPath(str(f))
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(f))):
            QMessageBox.information(self.parent, "Linstruct", f"Open this file in your image editor; Linstruct "
                                    f"picks up the changes when you save it:\n{f}")

    def _changed(self, path: str) -> None:
        t = self._timers.get(path)
        if t is None:
            t = self._timers[path] = QTimer()
            t.setSingleShot(True)
            t.timeout.connect(lambda p=path: self._apply(p))
        t.start(400)                     # editors write in several steps

    def _apply(self, path: str) -> None:
        if path not in self.watch.files() and os.path.exists(path):
            self.watch.addPath(path)     # some editors replace the file
        job = self.jobs.get(path)
        if job is None or not os.path.exists(path) or self.ctx.proj is None:
            return
        data = read_image(path)
        if data:
            label, apply = job
            do_edit(self.ctx, self.parent, label, lambda: apply(data))

    def cleanup(self) -> None:
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)


# ---- animation editor ----------------------------------------------------------------------------------------

def _checker(p: QPainter, r: QRectF) -> None:
    p.fillRect(r, QColor("#9a9a9a"))
    s = 8
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#b4b4b4"))
    y = r.top()
    row = 0
    while y < r.bottom():
        x = r.left() + (s if row % 2 else 0)
        while x < r.right():
            p.drawRect(QRectF(x, y, min(s, r.right() - x), min(s, r.bottom() - y)))
            x += 2 * s
        y += s
        row += 1


class FrameCanvas(QWidget):
    """Shows one frame zoomed in; edits the hotspot, image points or collision polygon by mouse."""
    hotspot_set = Signal(float, float)
    point_moved = Signal(int, float, float)      # image point index
    poly_changed = Signal(list)                  # [(x, y)] normalised

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 260)
        self.img = QImage()
        self.hotspot = (0.5, 0.5)
        self.points: list[tuple[str, float, float]] = []
        self.poly: list[tuple[float, float]] = []
        self.mode = "hotspot"
        self.current_point = 0
        self._drag = None
        self.setMouseTracking(True)

    def set_frame(self, data: bytes | None, hotspot, points, poly) -> None:
        self.img = QImage.fromData(data) if data else QImage()
        self.hotspot, self.points, self.poly = hotspot, list(points), list(poly)
        self.update()

    def _rect(self) -> QRectF:
        if self.img.isNull():
            return QRectF(self.rect()).adjusted(20, 20, -20, -20)
        w, h = self.img.width(), self.img.height()
        z = max(0.1, min((self.width() - 40) / max(1, w), (self.height() - 40) / max(1, h), 16.0))
        if z > 1:
            z = float(int(z))
        return QRectF((self.width() - w * z) / 2, (self.height() - h * z) / 2, w * z, h * z)

    def _to_norm(self, pos) -> tuple[float, float]:
        r = self._rect()
        return ((pos.x() - r.left()) / max(1.0, r.width()), (pos.y() - r.top()) / max(1.0, r.height()))

    def _to_view(self, x: float, y: float) -> QPointF:
        r = self._rect()
        return QPointF(r.left() + x * r.width(), r.top() + y * r.height())

    def _poly_or_box(self) -> list[tuple[float, float]]:
        return self.poly or [(0, 0), (1, 0), (1, 1), (0, 1)]

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().window())
        r = self._rect()
        _checker(p, r)
        if not self.img.isNull():
            p.drawImage(r, self.img)
        p.setRenderHint(QPainter.Antialiasing)
        if self.mode == "collision":
            pts = [self._to_view(x, y) for x, y in self._poly_or_box()]
            p.setPen(QPen(QColor("#ff4040"), 1.5, Qt.SolidLine if self.poly else Qt.DashLine))
            p.setBrush(QColor(255, 64, 64, 50))
            p.drawPolygon(QPolygonF(pts))
            p.setBrush(QColor("#ff4040"))
            for q in pts:
                p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
        hp = self._to_view(*self.hotspot)
        pen = QPen(QColor("#ff3030") if self.mode == "hotspot" else QColor(255, 48, 48, 140), 2)
        p.setPen(pen)
        p.drawLine(QPointF(hp.x() - 8, hp.y()), QPointF(hp.x() + 8, hp.y()))
        p.drawLine(QPointF(hp.x(), hp.y() - 8), QPointF(hp.x(), hp.y() + 8))
        for i, (name, x, y) in enumerate(self.points):
            q = self._to_view(x, y)
            on = self.mode == "points" and i == self.current_point
            p.setPen(QPen(QColor("#2f80ff") if on else QColor(47, 128, 255, 140), 2))
            p.drawEllipse(q, 5, 5)
            p.drawText(q + QPointF(7, -6), f"{i + 1} {name}")
        p.setPen(self.palette().text().color())
        hint = {"hotspot": "Click to place the origin (hotspot).",
                "points": "Click to place the selected image point.",
                "collision": "Drag points to move them; double-click an edge to add a point; right-click a point to remove it."}
        p.drawText(QRectF(6, 4, self.width() - 12, 18), Qt.AlignLeft, hint[self.mode])
        if not self.img.isNull():
            p.drawText(QRectF(6, self.height() - 20, self.width() - 12, 18), Qt.AlignRight,
                       f"{self.img.width()} × {self.img.height()}")

    def _hit_poly(self, pos) -> int | None:
        for i, (x, y) in enumerate(self._poly_or_box()):
            q = self._to_view(x, y)
            if abs(q.x() - pos.x()) <= 6 and abs(q.y() - pos.y()) <= 6:
                return i
        return None

    def _snap(self, x: float, y: float) -> tuple[float, float]:
        """Snap to whole image pixels, like Construct 2."""
        if self.img.isNull():
            return x, y
        w, h = self.img.width(), self.img.height()
        return round(x * w) / w, round(y * h) / h

    def mousePressEvent(self, e) -> None:
        x, y = self._snap(*self._to_norm(e.position()))
        if self.mode == "hotspot" and e.button() == Qt.LeftButton:
            self.hotspot = (x, y)
            self._drag = "hotspot"
            self.update()
        elif self.mode == "points" and e.button() == Qt.LeftButton and self.points:
            i = min(self.current_point, len(self.points) - 1)
            self.points[i] = (self.points[i][0], x, y)
            self._drag = "point"
            self.update()
        elif self.mode == "collision":
            i = self._hit_poly(e.position())
            if e.button() == Qt.RightButton and i is not None:
                pts = self._poly_or_box()
                if len(pts) > 3:
                    del pts[i]
                    self.poly = pts
                    self.poly_changed.emit(self.poly)
                    self.update()
            elif e.button() == Qt.LeftButton and i is not None:
                self.poly = self._poly_or_box()
                self._drag = ("poly", i)

    def mouseDoubleClickEvent(self, e) -> None:
        if self.mode != "collision":
            return
        pts = self._poly_or_box()
        pos = e.position()
        best, bi = None, None
        for i in range(len(pts)):
            a, b = self._to_view(*pts[i]), self._to_view(*pts[(i + 1) % len(pts)])
            mx, my = (a.x() + b.x()) / 2, (a.y() + b.y()) / 2
            d = (mx - pos.x()) ** 2 + (my - pos.y()) ** 2
            if best is None or d < best:
                best, bi = d, i
        if bi is not None:
            pts.insert(bi + 1, self._snap(*self._to_norm(pos)))
            self.poly = pts
            self.poly_changed.emit(self.poly)
            self.update()

    def mouseMoveEvent(self, e) -> None:
        if not self._drag:
            return
        x, y = self._snap(*self._to_norm(e.position()))
        if self._drag == "hotspot":
            self.hotspot = (x, y)
        elif self._drag == "point":
            i = min(self.current_point, len(self.points) - 1)
            self.points[i] = (self.points[i][0], x, y)
        elif isinstance(self._drag, tuple):
            self.poly[self._drag[1]] = (x, y)
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        d, self._drag = self._drag, None
        if d == "hotspot":
            self.hotspot_set.emit(*self.hotspot)
        elif d == "point":
            i = min(self.current_point, len(self.points) - 1)
            self.point_moved.emit(i, self.points[i][1], self.points[i][2])
        elif isinstance(d, tuple):
            self.poly_changed.emit(self.poly)


class AnimationEditor(QDialog):
    """Animations, frames, origin, image points and collision polygons of a Sprite."""

    def __init__(self, ctx: Context, type_name: str, external: ExternalEdits | None = None, parent=None):
        super().__init__(parent)
        self.ctx, self.type_name, self.external = ctx, type_name, external
        self.setWindowTitle(f"Edit animations: {type_name}")
        self.resize(1000, 680)
        self.anim: str | None = None
        self.frame = 0
        self._loading = False

        # animations
        self.anims = QListWidget()
        self.anims.currentItemChanged.connect(self._anim_selected)
        self.anims.itemDoubleClicked.connect(lambda _it: self._rename_anim())
        arow, _ = _buttons(("Add", self._add_anim), ("Rename", self._rename_anim), ("Delete", self._delete_anim))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0, 1000)
        self.speed.setDecimals(2)
        self.loop = QCheckBox("Loop")
        self.pingpong = QCheckBox("Ping-pong")
        self.repeat_count = QSpinBox()
        self.repeat_count.setRange(1, 100000)
        self.repeat_to = QSpinBox()
        self.repeat_to.setRange(0, 100000)
        self.speed.editingFinished.connect(lambda: self._anim_attr("speed", fmt_num(self.speed.value())))
        self.loop.toggled.connect(lambda on: self._anim_attr("loop", "1" if on else "0"))
        self.pingpong.toggled.connect(lambda on: self._anim_attr("pingpong", "1" if on else "0"))
        self.repeat_count.editingFinished.connect(lambda: self._anim_attr("repeatcount", str(self.repeat_count.value())))
        self.repeat_to.editingFinished.connect(lambda: self._anim_attr("repeatto", str(self.repeat_to.value())))
        aform = QFormLayout()
        aform.addRow("Speed (frames/s):", self.speed)
        aform.addRow(self.loop)
        aform.addRow("Repeat count:", self.repeat_count)
        aform.addRow("Repeat to frame:", self.repeat_to)
        aform.addRow(self.pingpong)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("<b>Animations</b>"))
        ll.addWidget(self.anims, 1)
        ll.addLayout(arow)
        box = QGroupBox("Animation properties")
        box.setLayout(aform)
        ll.addWidget(box)

        # canvas + tools
        self.canvas = FrameCanvas()
        self.canvas.hotspot_set.connect(self._hotspot)
        self.canvas.point_moved.connect(self._point_moved)
        self.canvas.poly_changed.connect(self._poly)
        modes = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        for key, text in (("hotspot", "Origin"), ("points", "Image points"), ("collision", "Collision polygon")):
            rb = QRadioButton(text)
            rb.setChecked(key == "hotspot")
            rb.toggled.connect(lambda on, k=key: on and self._mode(k))
            self.mode_group.addButton(rb)
            modes.addWidget(rb)
        modes.addStretch(1)
        self.all_frames = QCheckBox("Apply to whole animation")
        self.all_frames.setToolTip("Origin and image point changes go to every frame of this animation")
        modes.addWidget(self.all_frames)
        self.points_list = QListWidget()
        self.points_list.setMaximumWidth(200)
        self.points_list.currentRowChanged.connect(self._point_selected)
        self.points_list.itemDoubleClicked.connect(lambda _it: self._rename_point())
        prow, self.point_btns = _buttons(("Add", self._add_point), ("Rename", self._rename_point),
                                         ("Delete", self._delete_point))
        self.poly_btns = QWidget()
        pl = QVBoxLayout(self.poly_btns)
        pl.setContentsMargins(0, 0, 0, 0)
        for text, fn in (("Set to bounding box", lambda: self._poly([(0, 0), (1, 0), (1, 1), (0, 1)])),
                         ("Remove custom polygon", lambda: self._poly(None))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            pl.addWidget(b)
        pl.addStretch(1)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        self.points_box = QWidget()
        pb = QVBoxLayout(self.points_box)
        pb.setContentsMargins(0, 0, 0, 0)
        pb.addWidget(QLabel("Image points"))
        pb.addWidget(self.points_list, 1)
        pb.addLayout(prow)
        sl.addWidget(self.points_box)
        sl.addWidget(self.poly_btns)
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.addLayout(modes)
        crow = QHBoxLayout()
        crow.addWidget(self.canvas, 1)
        crow.addWidget(side)
        ml.addLayout(crow, 1)

        # frames
        self.frames = QListWidget()
        self.frames.setViewMode(QListView.IconMode)
        self.frames.setFlow(QListView.LeftToRight)
        self.frames.setWrapping(False)
        self.frames.setIconSize(QSize(56, 56))
        self.frames.setFixedHeight(100)
        self.frames.setMovement(QListView.Static)
        self.frames.setDragDropMode(QAbstractItemView.NoDragDrop)
        self.frames.currentRowChanged.connect(self._frame_selected)
        self.frames.itemDoubleClicked.connect(lambda _it: self._edit_image())
        frow, _ = _buttons(("Edit image…", self._edit_image), ("Add frames from files…", self._add_frames),
                           ("Add blank", self._add_blank), ("Duplicate", self._dup_frame),
                           ("Replace…", self._replace_frame), ("Delete", self._delete_frame),
                           ("◀", lambda: self._move_frame(-1)), ("▶", lambda: self._move_frame(1)),
                           ("External editor", self._external), ("Export…", self._export_frame),
                           (None, None), ("Close", self.accept))
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.01, 1000)
        self.duration.setDecimals(2)
        self.duration.setPrefix("Frame duration ×")
        self.duration.editingFinished.connect(self._duration)
        frow.insertWidget(frow.count() - 2, self.duration)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(mid)
        split.setStretchFactor(1, 1)
        split.setSizes([260, 740])
        lay = QVBoxLayout(self)
        lay.addWidget(split, 1)
        lay.addWidget(QLabel("<b>Frames</b>"))
        lay.addWidget(self.frames)
        lay.addLayout(frow)
        ctx.changed.connect(self._changed)
        self._mode("hotspot")
        self.refresh()

    # model access
    def _t(self):
        return E.type_el(self.ctx.c2, self.type_name)

    def _anim_el(self):
        t = self._t()
        if t is None or self.anim is None:
            return None
        return next((a for a in t.iter("animation") if a.get("name") == self.anim), None)

    def _frame_data(self, i: int) -> bytes | None:
        return self.ctx.proj.files.get(E._frame_rel(self.type_name, self.anim or "", i))

    def _changed(self, rel: str) -> None:
        if self.isVisible() and not getattr(self, "_pending", False):
            self._pending = True
            QTimer.singleShot(0, self._deferred)

    def _deferred(self) -> None:
        self._pending = False
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        t = self._t()
        if t is None:
            self.close()
            return
        self._loading = True
        names = [a.get("name") for a in t.iter("animation")]
        if self.anim not in names:
            self.anim = names[0] if names else None
        self.anims.clear()
        for n in names:
            a = next(x for x in t.iter("animation") if x.get("name") == n)
            fr = a.find("frame")
            data = self.ctx.proj.files.get(E._frame_rel(self.type_name, n, 0))
            it = QListWidgetItem(QIcon(self._thumb(data, 24)), f"{n}  ({len(a.findall('frame'))})")
            it.setData(ROLE, n)
            self.anims.addItem(it)
            if n == self.anim:
                self.anims.setCurrentItem(it)
        a = self._anim_el()
        if a is not None:
            self.speed.setValue(float(a.get("speed", "5") or 0))
            self.loop.setChecked(a.get("loop") == "1")
            self.pingpong.setChecked(a.get("pingpong") == "1")
            self.repeat_count.setValue(int(float(a.get("repeatcount", "1") or 1)))
            self.repeat_to.setValue(int(float(a.get("repeatto", "0") or 0)))
            frames = a.findall("frame")
            self.frame = max(0, min(self.frame, len(frames) - 1))
            self.frames.clear()
            for i in range(len(frames)):
                self.frames.addItem(QListWidgetItem(QIcon(self._thumb(self._frame_data(i), 56)), str(i)))
            self.frames.setCurrentRow(self.frame)
            self._load_frame()
        self._loading = False

    @staticmethod
    def _thumb(data: bytes | None, size: int) -> QPixmap:
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        if data:
            img = QImage.fromData(data)
            if not img.isNull():
                img = img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                p = QPainter(pm)
                p.drawImage((size - img.width()) // 2, (size - img.height()) // 2, img)
                p.end()
        return pm

    def _load_frame(self) -> None:
        a = self._anim_el()
        if a is None:
            return
        frames = a.findall("frame")
        if not frames:
            return
        fr = frames[self.frame]
        hs = (float(fr.get("hotspotX", "0.5")), float(fr.get("hotspotY", "0.5")))
        pts = [(ip.get("name", ""), float(ip.get("x", "0")), float(ip.get("y", "0"))) for ip in fr.findall("image-point")]
        cp = fr.find("collision-poly")
        poly = [(float(q.get("x", "0")), float(q.get("y", "0"))) for q in cp.findall("point")] if cp is not None else []
        self.canvas.set_frame(self._frame_data(self.frame), hs, pts, poly)
        self.duration.setValue(float(fr.get("duration", "1") or 1))
        row = self.points_list.currentRow()
        self.points_list.blockSignals(True)
        self.points_list.clear()
        for i, (n, x, y) in enumerate(pts):
            self.points_list.addItem(f"{i + 1}: {n}")
        self.points_list.setCurrentRow(max(0, min(row, len(pts) - 1)) if pts else -1)
        self.points_list.blockSignals(False)
        self.canvas.current_point = max(0, self.points_list.currentRow())

    # selection
    def _anim_selected(self, it, _prev) -> None:
        if self._loading or it is None:
            return
        self.anim = it.data(ROLE)
        self.frame = 0
        self.refresh()

    def _frame_selected(self, row: int) -> None:
        if self._loading or row < 0:
            return
        self.frame = row
        self._load_frame()

    def _mode(self, key: str) -> None:
        self.canvas.mode = key
        self.points_box.setVisible(key == "points")
        self.poly_btns.setVisible(key == "collision")
        self.canvas.update()

    def _point_selected(self, row: int) -> None:
        self.canvas.current_point = max(0, row)
        self.canvas.update()

    # edits
    def _edit(self, label: str, fn) -> None:
        do_edit(self.ctx, self, label, fn)
        self.refresh()

    def _anim_attr(self, key: str, value: str) -> None:
        a = self._anim_el()
        if self._loading or a is None or a.get(key) == value:
            return
        anim = self.anim
        self._edit("Animation property", lambda: E.set_animation_attr(self.ctx.c2, self.type_name, anim, key, value))

    def _add_anim(self) -> None:
        name = ask_text(self, "Add animation", "Name:", E.unique_name([a.get("name") for a in self._t().iter("animation")],
                                                                      "Animation1"))
        if name:
            if do_edit(self.ctx, self, "Add animation", lambda: E.add_animation(self.ctx.c2, self.type_name, name)):
                self.anim = name
            self.refresh()

    def _rename_anim(self) -> None:
        old = self.anim
        new = ask_text(self, "Rename animation", "New name:", old or "")
        if old and new and new != old:
            if do_edit(self.ctx, self, "Rename animation",
                       lambda: E.rename_animation(self.ctx.c2, self.type_name, old, new) or True):
                self.anim = new
            self.refresh()

    def _delete_anim(self) -> None:
        old = self.anim
        if old and QMessageBox.question(self, "Delete animation", f"Delete animation '{old}'?") == QMessageBox.Yes:
            self._edit("Delete animation", lambda: E.delete_animation(self.ctx.c2, self.type_name, old))

    def _add_frames(self) -> None:
        imgs = pick_images(self, many=True)
        anim, at = self.anim, self.frame + 1

        def fn():
            for k, d in enumerate(imgs):
                E.add_frame(self.ctx.c2, self.type_name, anim, d, at + k, copy_from=at - 1)
        if imgs:
            self.frame = at
            self._edit("Add frames", fn)

    def _edit_image(self) -> None:
        from .image_editor import ImageEditor
        anim, i, tn = self.anim, self.frame, self.type_name
        data = self._frame_data(i)
        if anim is None:
            return
        ImageEditor(data or b"", f"{tn} / {anim} / frame {i}",
                    lambda d: self._edit("Edit frame image",
                                         lambda: E.replace_frame_image(self.ctx.c2, tn, anim, i, d)), self).exec()

    def _add_blank(self) -> None:
        anim, at = self.anim, self.frame + 1
        data = self._frame_data(self.frame)
        w, h = E.png_size(data) if data else (64, 64)
        img = QImage(max(1, w), max(1, h), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        from .image_editor import png_bytes
        blank = png_bytes(img)
        self.frame = at
        self._edit("Add frame", lambda: E.add_frame(self.ctx.c2, self.type_name, anim, blank, at, copy_from=at - 1))

    def _dup_frame(self) -> None:
        anim, i = self.anim, self.frame
        data = self._frame_data(i)
        if data:
            self.frame = i + 1
            self._edit("Duplicate frame", lambda: E.add_frame(self.ctx.c2, self.type_name, anim, data, i + 1, copy_from=i))

    def _replace_frame(self) -> None:
        imgs = pick_images(self)
        anim, i = self.anim, self.frame
        if imgs:
            self._edit("Replace frame image", lambda: E.replace_frame_image(self.ctx.c2, self.type_name, anim, i, imgs[0]))

    def _delete_frame(self) -> None:
        anim, i = self.anim, self.frame
        self._edit("Delete frame", lambda: E.delete_frame(self.ctx.c2, self.type_name, anim, i))

    def _move_frame(self, d: int) -> None:
        anim, i = self.anim, self.frame
        n = self.frames.count()
        if 0 <= i + d < n:
            self.frame = i + d
            self._edit("Move frame", lambda: E.move_frame(self.ctx.c2, self.type_name, anim, i, i + d))

    def _external(self) -> None:
        if self.external is None:
            return
        anim, i = self.anim, self.frame
        data = self._frame_data(i)
        if data:
            tn = self.type_name
            self.external.open(f"{tn}-{anim}-{i:03d}.png", data, "Edit frame image",
                               lambda d: E.replace_frame_image(self.ctx.c2, tn, anim, i, d))

    def _export_frame(self) -> None:
        data = self._frame_data(self.frame)
        if not data:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export frame", str(Path.home() / f"{self.type_name}-{self.anim}-{self.frame}.png"),
                                           "PNG image (*.png)")
        if p:
            Path(p).write_bytes(data)

    def _duration(self) -> None:
        anim, i, v = self.anim, self.frame, self.duration.value()
        a = self._anim_el()
        if self._loading or a is None or abs(float(a.findall("frame")[i].get("duration", "1")) - v) < 1e-9:
            return
        self._edit("Frame duration", lambda: E.set_frame(self.ctx.c2, self.type_name, anim, i, duration=v))

    def _hotspot(self, x: float, y: float) -> None:
        anim, i, allf = self.anim, self.frame, self.all_frames.isChecked()
        self._edit("Set origin", lambda: E.set_frame(self.ctx.c2, self.type_name, anim, i, hotspot=(x, y), all_frames=allf))

    def _set_points(self, pts, label: str) -> None:
        anim, i, allf = self.anim, self.frame, self.all_frames.isChecked()

        def fn():
            if allf:     # keep each frame's own positions for points it already has
                a = next(x for x in E.type_el(self.ctx.c2, self.type_name).iter("animation") if x.get("name") == anim)
                for k, fr in enumerate(a.findall("frame")):
                    if k == i:
                        continue
                    own = {ip.get("name"): (float(ip.get("x")), float(ip.get("y"))) for ip in fr.findall("image-point")}
                    E.set_frame(self.ctx.c2, self.type_name, anim, k,
                                image_points=[(n, *own.get(n, (x, y))) for n, x, y in pts])
            E.set_frame(self.ctx.c2, self.type_name, anim, i, image_points=pts)
        self._edit(label, fn)

    def _point_moved(self, idx: int, x: float, y: float) -> None:
        pts = list(self.canvas.points)
        if self.all_frames.isChecked():
            anim, allf = self.anim, True
            name = pts[idx][0]

            def fn():
                a = next(q for q in E.type_el(self.ctx.c2, self.type_name).iter("animation") if q.get("name") == anim)
                for k, fr in enumerate(a.findall("frame")):
                    cur = [(ip.get("name"), float(ip.get("x")), float(ip.get("y"))) for ip in fr.findall("image-point")]
                    cur = [(n, x, y) if n == name else (n, cx, cy) for n, cx, cy in cur]
                    E.set_frame(self.ctx.c2, self.type_name, anim, k, image_points=cur)
            self._edit("Move image point", fn)
        else:
            self._set_points(pts, "Move image point")

    def _add_point(self) -> None:
        pts = list(self.canvas.points)
        name = ask_text(self, "Add image point", "Name:", f"Imagepoint {len(pts) + 1}")
        if name:
            pts.append((name, 0.5, 0.5))
            self._set_points(pts, "Add image point")
            self.points_list.setCurrentRow(len(pts) - 1)

    def _rename_point(self) -> None:
        r = self.points_list.currentRow()
        pts = list(self.canvas.points)
        if 0 <= r < len(pts):
            name = ask_text(self, "Rename image point", "Name:", pts[r][0])
            if name:
                old = pts[r][0]
                anim = self.anim

                def fn():
                    a = next(q for q in E.type_el(self.ctx.c2, self.type_name).iter("animation") if q.get("name") == anim)
                    for ip in a.iter("image-point"):           # same point on every frame
                        if ip.get("name") == old:
                            ip.set("name", name)
                    self.ctx.proj.mark_dirty(self.ctx.proj.caproj_name)
                self._edit("Rename image point", fn)

    def _delete_point(self) -> None:
        r = self.points_list.currentRow()
        pts = list(self.canvas.points)
        if 0 <= r < len(pts):
            del pts[r]
            self._set_points(pts, "Delete image point")

    def _poly(self, pts) -> None:
        anim, i = self.anim, self.frame
        self._edit("Collision polygon", lambda: E.set_frame(self.ctx.c2, self.type_name, anim, i,
                                                            collision=[tuple(p) for p in pts] if pts else None))
