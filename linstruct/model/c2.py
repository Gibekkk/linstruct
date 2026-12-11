"""Typed views over the Construct 2 XML documents.

The wrappers never copy data out of the XML: getters read the element and
setters write to it and mark the file dirty. Anything the editor does not
understand stays untouched in the tree and is saved as it was.
"""
from __future__ import annotations

import random
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Iterator

from .project import Project
from .xmlio import child_text, set_child_text


def new_sid(proj: Project | None = None) -> str:
    """C2 SIDs are random 15-digit integers, unique within the project."""
    used = proj_sids(proj) if proj is not None else set()
    while True:
        s = str(random.randint(10**14, 10**15 - 1))
        if s not in used:
            return s


def proj_sids(proj: Project) -> set[str]:
    sids: set[str] = set()
    for rel in proj.files:
        if rel.endswith(".xml") or rel.endswith(".caproj"):
            if rel.endswith(".uistate.xml"):
                continue
            try:
                root = proj.doc(rel)
            except Exception:
                continue
            for el in root.iter():
                s = el.get("sid")
                if s:
                    sids.add(s)
                if el.tag == "sid" and el.text:
                    sids.add(el.text)
    return sids


# ---- object types ----------------------------------------------------------------

@dataclass
class Animation:
    obj: "ObjectType"
    el: ET.Element

    @property
    def name(self) -> str:
        return self.el.get("name", "")

    @property
    def frames(self) -> list[ET.Element]:
        return self.el.findall("frame")

    @property
    def speed(self) -> float:
        return float(self.el.get("speed", "5"))

    @property
    def loop(self) -> bool:
        return self.el.get("loop", "0") == "1"

    def frame_path(self, i: int) -> str:
        # C2 names frames 000.png, 001.png ... per animation
        return f"Animations/{self.obj.name}/{self.name}/{i:03d}.png"


@dataclass
class ObjectType:
    proj: Project
    el: ET.Element
    folder_path: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return self.el.get("name", "")

    @property
    def sid(self) -> str:
        return self.el.get("sid", "")

    @property
    def plugin(self) -> str:
        p = self.el.find("plugin")
        return p.get("id", "") if p is not None else ""

    @property
    def is_global(self) -> bool:
        return self.el.get("global") == "1"     # an attribute: <object-type global="1" ...>

    def animations(self) -> list[Animation]:
        out: list[Animation] = []
        af = self.el.find("animation-folder")
        if af is None:
            return out

        def walk(f: ET.Element) -> None:
            for c in f:
                if c.tag == "animation":
                    out.append(Animation(self, c))
                elif c.tag == "animation-folder":
                    walk(c)
        walk(af)
        return out

    def animation(self, name: str) -> Animation | None:
        for a in self.animations():
            if a.name.lower() == name.lower():
                return a
        anims = self.animations()
        return anims[0] if anims and not name else None

    def texture_path(self) -> str | None:
        """Single-texture plugins (Tiled Background, 9-patch, ...)."""
        cand = f"Textures/{self.name}.png"
        return cand if self.proj.has(cand) else None

    def preview_image(self) -> bytes | None:
        anims = self.animations()
        if anims and anims[0].frames:
            rel = anims[0].frame_path(0)
            if self.proj.has(rel):
                return self.proj.files[rel]
        t = self.texture_path()
        return self.proj.files[t] if t else None

    def instance_variables(self) -> list[ET.Element]:
        iv = self.el.find("instance-variables")
        return list(iv) if iv is not None else []

    def behaviors(self) -> list[ET.Element]:
        bt = self.el.find("behaviors")
        return list(bt) if bt is not None else []


@dataclass
class Family:
    proj: Project
    el: ET.Element

    @property
    def name(self) -> str:
        return self.el.get("name", "")

    @property
    def plugin(self) -> str:
        return self.el.get("plugin-id", "")

    @property
    def members(self) -> list[str]:
        m = self.el.find("members")
        return [c.text or "" for c in m] if m is not None else []


# ---- layouts ---------------------------------------------------------------------------

WORLD_FIELDS = ("x", "y", "z", "width", "height", "depth", "hotspotX", "hotspotY", "angle", "opacity")


@dataclass
class Instance:
    layout: "Layout"
    el: ET.Element

    @property
    def type(self) -> str:
        return self.el.get("type", "")

    @property
    def uid(self) -> int:
        return int(self.el.get("uid", "0"))

    def world(self, key: str, default: float = 0.0) -> float:
        w = self.el.find("world")
        if w is None:
            return default
        try:
            return float(child_text(w, key, str(default)))
        except ValueError:
            return default

    def set_world(self, key: str, value: float) -> None:
        w = self.el.find("world")
        if w is None:
            w = ET.SubElement(self.el, "world")
        set_child_text(w, key, fmt_num(value))
        self.layout.touch()

    def properties(self) -> list[ET.Element]:
        p = self.el.find("properties")
        return list(p) if p is not None else []

    def set_property(self, tag: str, value: str) -> None:
        p = self.el.find("properties")
        if p is None:
            p = ET.SubElement(self.el, "properties")
        set_child_text(p, tag, value)
        self.layout.touch()

    def instance_variables(self) -> list[ET.Element]:
        iv = self.el.find("instance-variables")
        return list(iv) if iv is not None else []

    def set_instance_variable(self, tag: str, value: str) -> None:
        iv = self.el.find("instance-variables")
        if iv is None:
            iv = ET.SubElement(self.el, "instance-variables")
        set_child_text(iv, tag, value)
        self.layout.touch()

    @property
    def initial_animation(self) -> str:
        p = self.el.find("properties")
        return child_text(p, "initial-animation", "") if p is not None else ""


@dataclass
class Layer:
    layout: "Layout"
    el: ET.Element

    @property
    def name(self) -> str:
        return self.el.get("name", "")

    @property
    def visible(self) -> bool:
        return child_text(self.el, "initially-visible", "1") == "1"

    @property
    def background(self) -> tuple[int, int, int]:
        try:
            r, g, b = (int(x) for x in child_text(self.el, "background-color", "255,255,255").split(","))
            return r, g, b
        except ValueError:
            return 255, 255, 255

    @property
    def transparent(self) -> bool:
        return child_text(self.el, "transparent", "0") == "1"

    @property
    def parallax(self) -> tuple[float, float]:
        p = self.el.find("parallax")
        if p is None:
            return 1.0, 1.0
        return float(child_text(p, "x", "1")), float(child_text(p, "y", "1"))

    def instances(self) -> list[Instance]:
        i = self.el.find("instances")
        return [Instance(self.layout, c) for c in i.findall("instance")] if i is not None else []

    def _instances_el(self) -> ET.Element:
        i = self.el.find("instances")
        if i is None:
            # keep C2's element order: instances come before <effects>
            i = ET.Element("instances")
            eff = self.el.find("effects")
            idx = list(self.el).index(eff) if eff is not None else len(self.el)
            self.el.insert(idx, i)
        return i

    def add_instance_element(self, el: ET.Element) -> Instance:
        self._instances_el().append(el)
        self.layout.touch()
        return Instance(self.layout, el)

    def remove_instance(self, inst: Instance) -> None:
        self._instances_el().remove(inst.el)
        self.layout.touch()


@dataclass
class Layout:
    proj: Project
    rel: str              # "Layouts/Menu Page.xml"

    @property
    def el(self) -> ET.Element:
        return self.proj.doc(self.rel)

    def touch(self) -> None:
        self.proj.mark_dirty(self.rel)

    @property
    def name(self) -> str:
        return child_text(self.el, "name")

    @property
    def event_sheet(self) -> str:
        return child_text(self.el, "event-sheet")

    @property
    def size(self) -> tuple[float, float]:
        s = self.el.find("size")
        if s is None:
            return 1280.0, 1024.0
        return float(child_text(s, "width", "1280")), float(child_text(s, "height", "1024"))

    @property
    def margins(self) -> tuple[float, float]:
        m = self.el.find("margins")
        if m is None:
            return 500.0, 500.0
        return float(child_text(m, "horizontal", "500")), float(child_text(m, "vertical", "500"))

    def layers(self) -> list[Layer]:
        ls = self.el.find("layers")
        return [Layer(self, c) for c in ls.findall("layer")] if ls is not None else []

    def all_instances(self) -> Iterator[Instance]:
        for l in self.layers():
            yield from l.instances()
        nw = self.el.find("nonworld-instances")
        if nw is not None:
            for c in nw.findall("instance"):
                yield Instance(self, c)


# ---- event sheets ------------------------------------------------------------------------

@dataclass
class EventSheet:
    proj: Project
    rel: str              # "Event sheets/Menu Page.xml"

    @property
    def el(self) -> ET.Element:
        return self.proj.doc(self.rel)

    def touch(self) -> None:
        self.proj.mark_dirty(self.rel)

    @property
    def name(self) -> str:
        return child_text(self.el, "name")

    @property
    def events(self) -> ET.Element:
        ev = self.el.find("events")
        if ev is None:
            ev = ET.SubElement(self.el, "events")
        return ev


# ---- the project index ------------------------------------------------------------------

@dataclass
class TreeFolder:
    name: str
    kind: str                       # "objects", "layouts", "events", "families", "sounds", "music", "files"
    children: list                  # TreeFolder | ObjectType | Layout | EventSheet | Family | str


class C2Project:
    """High-level access to a loaded Project."""

    def __init__(self, proj: Project):
        self.proj = proj

    @property
    def root(self) -> ET.Element:
        return self.proj.caproj

    @property
    def name(self) -> str:
        return child_text(self.root, "name", "Untitled")

    @property
    def window_size(self) -> tuple[int, int]:
        ws = self.root.find("window-size")
        if ws is None:
            return 640, 480
        return int(float(child_text(ws, "width", "640"))), int(float(child_text(ws, "height", "480")))

    # object types
    def object_types(self) -> list[ObjectType]:
        out: list[ObjectType] = []

        def walk(f: ET.Element, path: tuple[str, ...]) -> None:
            for c in f:
                if c.tag == "object-type":
                    out.append(ObjectType(self.proj, c, path))
                elif c.tag == "object-folder":
                    walk(c, path + (c.get("name", ""),))
        of = self.root.find("object-folder")
        if of is not None:
            walk(of, ())
        return out

    def object_type(self, name: str) -> ObjectType | None:
        for t in self.object_types():
            if t.name == name:
                return t
        return None

    def families(self) -> list[Family]:
        f = self.root.find("families")
        return [Family(self.proj, c) for c in f.findall("family")] if f is not None else []

    def family(self, name: str) -> Family | None:
        for f in self.families():
            if f.name == name:
                return f
        return None

    # layouts / event sheets (the caproj lists them by file name, in folders)
    def _listed(self, folder_tag: str, item_tag: str) -> list[tuple[tuple[str, ...], str]]:
        out: list[tuple[tuple[str, ...], str]] = []

        def walk(f: ET.Element, path: tuple[str, ...]) -> None:
            for c in f:
                if c.tag == item_tag and c.text:
                    out.append((path, c.text))
                elif c.tag == folder_tag:
                    walk(c, path + (c.get("name", ""),))
        root = self.root.find(folder_tag)
        if root is not None:
            walk(root, ())
        return out

    def layouts(self) -> list[Layout]:
        return [Layout(self.proj, f"Layouts/{fn}") for _, fn in self._listed("layout-folder", "layout")]

    def event_sheets(self) -> list[EventSheet]:
        return [EventSheet(self.proj, f"Event sheets/{fn}") for _, fn in self._listed("event-folder", "event-sheet")]

    def layout(self, name: str) -> Layout | None:
        for l in self.layouts():
            if l.name == name or l.rel.endswith(f"/{name}.xml"):
                return l
        return None

    def event_sheet(self, name: str) -> EventSheet | None:
        for e in self.event_sheets():
            if e.name == name or e.rel.endswith(f"/{name}.xml"):
                return e
        return None

    def tree(self) -> list[TreeFolder]:
        """Project bar structure, mirroring C2's own folders."""
        def folders(folder_tag: str, item_tag: str, kind: str, make) -> TreeFolder:
            def walk(f: ET.Element | None, name: str) -> TreeFolder:
                node = TreeFolder(name, kind, [])
                if f is None:
                    return node
                for c in f:
                    if c.tag == folder_tag:
                        node.children.append(walk(c, c.get("name", "")))
                    elif c.tag == item_tag:
                        item = make(c)
                        if item is not None:
                            node.children.append(item)
                return node
            return walk(self.root.find(folder_tag), "")

        objects = folders("object-folder", "object-type", "objects", lambda c: ObjectType(self.proj, c))
        layouts = folders("layout-folder", "layout", "layouts",
                          lambda c: Layout(self.proj, f"Layouts/{c.text}") if c.text else None)
        events = folders("event-folder", "event-sheet", "events",
                         lambda c: EventSheet(self.proj, f"Event sheets/{c.text}") if c.text else None)
        # sound/music/file folders nest as <file-folder>, unlike the others
        files = self._file_tree(self.root.find("files-folder"), "files")
        sounds = self._file_tree(self.root.find("sounds-folder"), "sounds")
        music = self._file_tree(self.root.find("music-folder"), "music")
        layouts.name, events.name, objects.name = "Layouts", "Event sheets", "Object types"
        sounds.name, music.name, files.name = "Sounds", "Music", "Files"
        fams = TreeFolder("Families", "families", self.families())
        return [layouts, events, objects, fams, sounds, music, files]

    def _file_tree(self, f: ET.Element | None, kind: str) -> TreeFolder:
        node = TreeFolder("", kind, [])
        if f is None:
            return node
        for c in f:
            if c.tag == "file-folder":
                sub = self._file_tree(c, kind)
                sub.name = c.get("name", "")
                node.children.append(sub)
            elif c.tag == "file":
                node.children.append(c.get("name", ""))
        return node

    # uid allocation (C2 keeps UIDs unique across the whole project)
    def next_uid(self) -> int:
        top = 0
        for l in self.layouts():
            for i in l.all_instances():
                top = max(top, i.uid)
        for gi in self.root.iter("global-instance"):
            try:
                top = max(top, int(gi.get("uid", "0")))
            except ValueError:
                pass
        return top + 1


def fmt_num(v: float) -> str:
    """Numbers as C2 writes them: integers without '.0', others shortest repr."""
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return repr(round(v, 10)).rstrip("0").rstrip(".")
