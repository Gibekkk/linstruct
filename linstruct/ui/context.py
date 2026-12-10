"""Shared editor state: the open project, the undo stack, change signals.

Every edit goes through an undo command that changes the XML and then calls
`ctx.changed.emit(rel)`, so all views refresh from the XML (the single source
of truth) and undo/redo just works.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from ..model.c2 import C2Project
from ..model.project import Project
from ..model.xmlio import set_child_text


class Context(QObject):
    changed = Signal(str)          # rel path of the file that changed ("" = project structure)
    selection = Signal(object)     # selected item (Instance, ObjectType, Layout, ...)
    project_loaded = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.proj: Project | None = None
        self.c2: C2Project | None = None
        self.undo = QUndoStack(self)
        self.c2_install: str = ""   # optional: path to a Construct 2 install (plugins, runtime)

    def load(self, proj: Project) -> None:
        self.proj = proj
        self.c2 = C2Project(proj)
        self.undo.clear()
        self.project_loaded.emit()

    def touch(self, rel: str) -> None:
        if self.proj is not None:
            self.proj.mark_dirty(rel)
        self.changed.emit(rel)


# ---- undo commands -----------------------------------------------------------------

class SetText(QUndoCommand):
    """Set the text of child <tag> of `parent` (or of `parent` itself if tag is None)."""

    def __init__(self, ctx: Context, rel: str, parent: ET.Element, tag: str | None,
                 value: str, label: str = "Change value", merge_id: int = -1):
        super().__init__(label)
        self.ctx, self.rel, self.parent, self.tag = ctx, rel, parent, tag
        self.new = value
        el = parent if tag is None else parent.find(tag)
        self.created = el is None
        self.old = el.text if el is not None else None
        self._merge = merge_id

    def _apply(self, value: str | None) -> None:
        if self.tag is None:
            self.parent.text = value
        elif value is None and self.created:
            el = self.parent.find(self.tag)
            if el is not None:
                self.parent.remove(el)
        else:
            set_child_text(self.parent, self.tag, value or "")
        self.ctx.touch(self.rel)

    def redo(self) -> None:
        self._apply(self.new)

    def undo(self) -> None:
        self._apply(self.old)

    def id(self) -> int:  # noqa: A003 - Qt API
        return self._merge

    def mergeWith(self, other: QUndoCommand) -> bool:  # consecutive drags of the same thing
        if isinstance(other, SetText) and other.parent is self.parent and other.tag == self.tag:
            self.new = other.new
            return True
        return False


class SetAttr(QUndoCommand):
    def __init__(self, ctx: Context, rel: str, el: ET.Element, key: str, value: str | None, label="Change attribute"):
        super().__init__(label)
        self.ctx, self.rel, self.el, self.key = ctx, rel, el, key
        self.new, self.old = value, el.get(key)

    def _apply(self, v: str | None) -> None:
        if v is None:
            self.el.attrib.pop(self.key, None)
        else:
            self.el.set(self.key, v)
        self.ctx.touch(self.rel)

    def redo(self) -> None:
        self._apply(self.new)

    def undo(self) -> None:
        self._apply(self.old)


class InsertElement(QUndoCommand):
    def __init__(self, ctx: Context, rel: str, parent: ET.Element, child: ET.Element,
                 index: int | None = None, label: str = "Insert"):
        super().__init__(label)
        self.ctx, self.rel, self.parent, self.child = ctx, rel, parent, child
        self.index = len(parent) if index is None else index

    def redo(self) -> None:
        self.parent.insert(self.index, self.child)
        self.ctx.touch(self.rel)

    def undo(self) -> None:
        self.parent.remove(self.child)
        self.ctx.touch(self.rel)


class RemoveElement(QUndoCommand):
    def __init__(self, ctx: Context, rel: str, parent: ET.Element, child: ET.Element, label: str = "Delete"):
        super().__init__(label)
        self.ctx, self.rel, self.parent, self.child = ctx, rel, parent, child
        self.index = list(parent).index(child)

    def redo(self) -> None:
        self.parent.remove(self.child)
        self.ctx.touch(self.rel)

    def undo(self) -> None:
        self.parent.insert(self.index, self.child)
        self.ctx.touch(self.rel)


class Callback(QUndoCommand):
    """Wrap an arbitrary do/undo pair (for multi-file operations)."""

    def __init__(self, label: str, do: Callable[[], None], undo: Callable[[], None]):
        super().__init__(label)
        self._do, self._undo = do, undo

    def redo(self) -> None:
        self._do()

    def undo(self) -> None:
        self._undo()
