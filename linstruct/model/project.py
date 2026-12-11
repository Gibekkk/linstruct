"""A Construct 2 project: a .capx archive or a folder with a .caproj file.

The project is held as a virtual file system: a dict of relative paths
("Layouts/Menu Page.xml", always with forward slashes here) to bytes. XML files
are parsed lazily; only files the editor changed are re-serialized on save, so
everything else is written back byte for byte.

Saving is atomic (write a temp file, then rename) and keeps the previous file
as <name>.bak, so a crash or a bug never leaves the user without a project.
"""
from __future__ import annotations

import copy
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import xmlio


class ProjectError(Exception):
    pass


@dataclass
class _ZipStyle:
    """How the original .capx archive was written, to write it back alike."""
    backslash: bool = True               # C2 stores "Animations\\Obj\\Anim\\000.png"
    compression: int = zipfile.ZIP_DEFLATED
    date_time: tuple = (1980, 1, 1, 0, 0, 0)
    order: list[str] = field(default_factory=list)


def _same_tree(a: ET.Element, b: ET.Element) -> bool:
    if a.tag != b.tag or a.attrib != b.attrib or (a.text or "") != (b.text or "") \
            or (a.tail or "") != (b.tail or "") or len(a) != len(b):
        return False
    return all(_same_tree(x, y) for x, y in zip(a, b))


@dataclass
class EditState:
    files: dict
    dirty: set
    removed: set
    docs: dict          # rel -> tree (None: not loaded)
    renames: list = field(default_factory=list)   # (old, new) file renames to reach this state


class Project:
    def __init__(self) -> None:
        self.path: Path | None = None     # .capx file or the .caproj file
        self.is_capx = False
        self.files: dict[str, bytes] = {}
        self._docs: dict[str, ET.Element] = {}
        self._dirty: set[str] = set()
        self._removed: set[str] = set()
        self._zip = _ZipStyle()
        self.caproj_name = ""             # e.g. "Sway or Beat It.caproj"
        self._cow: dict[str, ET.Element | None] | None = None   # see begin_edit()

    # ---- loading -------------------------------------------------------------

    @classmethod
    def open(cls, path: str | os.PathLike) -> "Project":
        p = Path(path)
        proj = cls()
        if p.is_dir():
            cands = sorted(p.glob("*.caproj"))
            if not cands:
                raise ProjectError(f"No .caproj file in {p}")
            p = cands[0]
        if p.suffix.lower() == ".capx":
            proj._load_capx(p)
        elif p.suffix.lower() == ".caproj":
            proj._load_folder(p)
        else:
            raise ProjectError(f"Not a Construct 2 project: {p}")
        proj.path = p
        return proj

    def _load_capx(self, p: Path) -> None:
        self.is_capx = True
        try:
            z = zipfile.ZipFile(p)
        except zipfile.BadZipFile as e:
            raise ProjectError(f"{p.name} is not a valid .capx archive: {e}") from e
        with z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if infos:
                self._zip.backslash = any("\\" in i.filename for i in infos)
                self._zip.compression = infos[0].compress_type
                self._zip.date_time = infos[0].date_time
            for i in infos:
                rel = i.filename.replace("\\", "/")
                self.files[rel] = z.read(i)
                self._zip.order.append(rel)
        self._find_caproj()

    def _load_folder(self, caproj: Path) -> None:
        root = caproj.parent
        for f in sorted(root.rglob("*")):
            if f.is_file():
                rel = f.relative_to(root).as_posix()
                if rel.endswith((".bak", ".backup1", ".backup2", ".backup3")):
                    continue
                self.files[rel] = f.read_bytes()
        self.caproj_name = caproj.name

    def _find_caproj(self) -> None:
        top = [k for k in self.files if "/" not in k and k.lower().endswith(".caproj")]
        if not top:
            raise ProjectError("The archive has no .caproj file at its top level")
        self.caproj_name = top[0]

    # ---- documents -------------------------------------------------------------

    def doc(self, rel: str) -> ET.Element:
        """Parsed XML for a project file (cached). Mark it dirty after editing."""
        if rel not in self._docs:
            if rel not in self.files:
                raise ProjectError(f"Missing project file: {rel}")
            self._docs[rel] = xmlio.parse(self.files[rel])
        if self._cow is not None and rel not in self._cow:
            # copy on first use, so the original tree stays intact for undo
            self._cow[rel] = self._docs[rel]
            self._docs[rel] = copy.deepcopy(self._docs[rel])
        return self._docs[rel]

    # ---- multi-file edits as one undoable step ----------------------------------
    def begin_edit(self) -> "EditState":
        """Start a structural edit. Documents read from now on are private copies; the trees
        other code holds (views, earlier undo commands) are never modified."""
        if self._cow is not None:
            raise ProjectError("Nested project edits")
        self._cow = {}
        self._renames = []
        return EditState(dict(self.files), set(self._dirty), set(self._removed), {})

    def end_edit(self, before: "EditState") -> "EditState":
        """Finish the edit; returns the after-state. Use apply_state() to undo / redo."""
        cow, self._cow = self._cow or {}, None
        for rel in list(cow):          # documents that were only read go back to the original tree
            orig, cur = cow[rel], self._docs.get(rel)
            if orig is not None and cur is not None and rel in self.files and _same_tree(orig, cur):
                self._docs[rel] = orig
                del cow[rel]
        before.docs = dict(cow)
        after = EditState(dict(self.files), set(self._dirty), set(self._removed),
                          {rel: self._docs.get(rel) for rel in cow})
        after.renames = list(getattr(self, "_renames", []))
        before.renames = [(n, o) for o, n in reversed(after.renames)]
        self._renames = []
        return after

    def abort_edit(self, before: "EditState") -> None:
        """Throw away everything done since begin_edit()."""
        after = self.end_edit(before)
        self.apply_state(before, after)
        self._dirty, self._removed = set(before.dirty), set(before.removed)

    def apply_state(self, state: "EditState", other: "EditState") -> set[str]:
        """Switch to `state` (the before- or after-state of an edit, `other` being the opposite one).
        Only what the edit itself changed is switched; returns those paths."""
        for rel, el in state.docs.items():
            if el is None:
                self._docs.pop(rel, None)
            else:
                self._docs[rel] = el
        files_changed = {r for r in set(state.files) | set(other.files)
                         if state.files.get(r) is not other.files.get(r)}
        for r in files_changed:
            if r in state.files:
                self.files[r] = state.files[r]
            else:
                self.files.pop(r, None)
                self._docs.pop(r, None)
        changed = set(state.docs) | files_changed
        for r in changed:
            if r in self.files:
                self._dirty.add(r)
                self._removed.discard(r)
            else:
                self._dirty.discard(r)
                self._removed.add(r)
        return changed

    def has(self, rel: str) -> bool:
        return rel in self.files

    def mark_dirty(self, rel: str) -> None:
        self._dirty.add(rel)

    @property
    def modified(self) -> bool:
        return bool(self._dirty or self._removed)

    def _cow_note(self, rel: str) -> None:
        if self._cow is not None and rel not in self._cow:
            self._cow[rel] = self._docs.get(rel)

    def set_file(self, rel: str, data: bytes) -> None:
        """Add/replace a non-XML file (e.g. an image)."""
        self._cow_note(rel)
        self.files[rel] = data
        self._docs.pop(rel, None)
        self._removed.discard(rel)
        self._dirty.add(rel)

    def add_doc(self, rel: str, root: ET.Element) -> None:
        self._cow_note(rel)
        self.files[rel] = b""
        self._docs[rel] = root
        self._removed.discard(rel)
        self._dirty.add(rel)

    def remove_file(self, rel: str) -> None:
        self._cow_note(rel)
        self.files.pop(rel, None)
        self._docs.pop(rel, None)
        self._dirty.discard(rel)
        self._removed.add(rel)

    def rename_file(self, old: str, new: str) -> None:
        self._cow_note(old)
        self._cow_note(new)
        if self._cow is not None:
            self._renames.append((old, new))
        data = self.files.pop(old)
        self.files[new] = data
        if old in self._docs:
            self._docs[new] = self._docs.pop(old)
        if old in self._dirty:
            self._dirty.discard(old)
            self._dirty.add(new)
        self._removed.add(old)
        self._removed.discard(new)
        self._dirty.add(new)

    @property
    def caproj(self) -> ET.Element:
        return self.doc(self.caproj_name)

    # ---- saving ---------------------------------------------------------------

    def _materialize(self) -> dict[str, bytes]:
        """Serialize dirty XML documents back into self.files."""
        for rel in sorted(self._dirty):
            if rel in self._docs:
                old = self.files.get(rel, b"")
                nl, bom = xmlio.detect_style(old) if old else ("\r\n", True)
                self.files[rel] = xmlio.serialize(self._docs[rel], nl, bom)
        return self.files

    def save(self, path: str | os.PathLike | None = None) -> Path:
        target = Path(path) if path else self.path
        if target is None:
            raise ProjectError("No file name to save to")
        files = self._materialize()
        if target.suffix.lower() == ".capx":
            self._save_capx(target, files)
            self.is_capx = True
        else:
            if target.suffix.lower() != ".caproj":
                target = target / self.caproj_name
            self._save_folder(target, files)
            self.is_capx = False
        self.path = target
        self._dirty.clear()
        self._removed.clear()
        return target

    def _ordered_names(self, files: dict[str, bytes]) -> list[str]:
        known = [n for n in self._zip.order if n in files]
        rest = sorted(n for n in files if n not in set(known))
        return known + rest

    def _save_capx(self, target: Path, files: dict[str, bytes]) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".linstruct-", suffix=".capx", dir=target.parent)
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w") as z:
                for rel in self._ordered_names(files):
                    name = rel.replace("/", "\\") if self._zip.backslash else rel
                    info = zipfile.ZipInfo(name, date_time=self._zip.date_time)
                    info.compress_type = self._zip.compression
                    info.external_attr = 0o644 << 16
                    z.writestr(info, files[rel])
            # verify before replacing the user's file
            with zipfile.ZipFile(tmp) as z:
                bad = z.testzip()
                if bad:
                    raise ProjectError(f"Written archive is corrupt at {bad}")
            if target.exists():
                shutil.copy2(target, target.with_name(target.name + ".bak"))
            os.replace(tmp, target)
            self._zip.order = self._ordered_names(files)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _save_folder(self, caproj: Path, files: dict[str, bytes]) -> None:
        root = caproj.parent
        root.mkdir(parents=True, exist_ok=True)
        for rel in self._removed:
            f = root / rel
            if f.is_file():
                f.unlink()
        for rel, data in files.items():
            f = root / rel
            if f.is_file() and f.read_bytes() == data:
                continue
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f".{f.name}.linstruct-tmp")
            tmp.write_bytes(data)
            if f.exists() and rel == self.caproj_name:
                shutil.copy2(f, f.with_name(f.name + ".bak"))
            os.replace(tmp, f)
        # drop now-empty folders left by removed files (C2 does the same)
        for d in sorted({(root / r).parent for r in self._removed}, key=lambda x: -len(x.parts)):
            while d != root and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
