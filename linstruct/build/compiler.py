"""Compile a Construct 2 project into the HTML5 runtime's data model.

The output is the `{"project": [...]}` structure that Construct 2's runtime
(preview.js / c2runtime.js, read from the user's install) loads from data.js,
plus the object reference table (objrefs.js) and the list of image, audio and
project files the build needs.
"""
from __future__ import annotations

import json
import math
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..model import builtin_aces as B
from ..model.aces import Catalog, _args, _s, strip_js_comments
from ..model.c2 import C2Project, Family, ObjectType
from ..model.project import Project
from ..model.xmlio import child_text
from . import expr as E


class CompileError(Exception):
    pass


# ---- edittime properties ------------------------------------------------------------------------

@dataclass
class Prop:
    kind: str          # ept_integer, ept_float, ept_text, ept_color, ept_font, ept_combo, ept_link, ept_section
    name: str
    default: object
    options: list[str]


def tag_of(name: str) -> str:
    """Property name -> XML tag, as Construct 2 writes it ("Max speed" -> "max-speed")."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _default(raw: str):
    raw = raw.strip()
    if "\x00" in raw:
        return _s(raw)
    m = re.fullmatch(r"cr\.RGB\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", raw)
    if m:
        return tuple(int(x) for x in m.groups())
    if raw in ("true", "false"):
        return raw == "true"
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return ""     # lang(...) and other expressions


def parse_properties(src: str) -> list[Prop]:
    src = strip_js_comments(src)
    m = re.search(r"property_list\s*=\s*\[", src)
    if not m:
        return []
    out = []
    for pm in re.finditer(r"new\s+cr\.Property\s*\(", src[m.end():]):
        args, _ = _args(src, m.end() + pm.end())
        if len(args) < 2:
            continue
        kind = args[0].strip()
        opts = _s(args[4]).split("|") if len(args) > 4 and kind == "ept_combo" else []
        out.append(Prop(kind, _s(args[1]), _default(args[2]) if len(args) > 2 else "", opts))
    return out


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    return (0, 0)


def c2_font_to_css(v: str) -> str:
    """"Arial,-16,700,1" -> "italic bold 12pt Arial" (Construct 2's runtime format)."""
    parts = v.split(",")
    face = parts[0].strip() or "Arial"
    try:
        size = abs(float(parts[1])) if len(parts) > 1 else 16.0
    except ValueError:
        size = 16.0
    try:
        weight = int(parts[2]) if len(parts) > 2 else 400
    except ValueError:
        weight = 400
    italic = len(parts) > 3 and parts[3].strip() not in ("", "0")
    pt = int(round(size * 0.75)) if len(parts) > 1 and parts[1].strip().startswith("-") else int(round(size))
    return ("italic " if italic else "") + ("bold " if weight >= 700 else "") + f"{pt}pt {face}"


# blend modes in Construct 2's order (the "effect" / "blend mode" property)
BLEND = ["normal", "additive", "xor", "copy", "destination over", "source in", "destination in",
         "source out", "destination out", "source atop", "destination atop"]

HOTSPOTS = {"top-left": (0, 0), "top": (0.5, 0), "top-right": (1, 0), "left": (0, 0.5), "center": (0.5, 0.5),
            "right": (1, 0.5), "bottom-left": (0, 1), "bottom": (0.5, 1), "bottom-right": (1, 1)}


def _num(s, default=0.0):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return default
    return int(v) if v.is_integer() and abs(v) < 2**53 else v


def _sid(s, key: str = ""):
    """SID as a number; very old projects lack some, so make a stable one from `key`."""
    try:
        return int(s)
    except (TypeError, ValueError):
        if not key:
            return 0
        import hashlib
        return 10**14 + int(hashlib.sha1(key.encode()).hexdigest(), 16) % (9 * 10**14)


# ---- the compiler ---------------------------------------------------------------------------------

@dataclass
class Asset:
    src: str          # path inside the project ("Animations/Player/Default/000.png")
    out: str          # file name in the build


@dataclass
class Build:
    data: dict
    objrefs: list[str]
    plugins: list[str]                 # plugin ids (runtime names)
    behaviors: list[str]
    images: list[Asset] = field(default_factory=list)
    media: list[Asset] = field(default_factory=list)      # sounds and music
    files: list[Asset] = field(default_factory=list)      # project files ("Files" folder)
    dependencies: list[str] = field(default_factory=list) # extra scripts from plugin settings
    warnings: list[str] = field(default_factory=list)
    # export only: {type name: [(frame entry, image path in the project)]} for sprite sheets
    sprite_frames: dict = field(default_factory=dict)
    generated: dict = field(default_factory=dict)         # {build file name: bytes} made at export


class Compiler(E.Resolver):
    def __init__(self, proj: Project, catalog: Catalog, *, export: bool = False, first_layout: str | None = None,
                 rename_types: bool = False, ref_order: list[str] | None = None):
        self.proj = proj
        self.c2 = C2Project(proj)
        self.cat = catalog
        self.export = export
        self.first_layout = first_layout
        self.rename_types = rename_types
        self.refs: list[str] = []
        self._refidx: dict[str, int] = {}
        for r in ref_order or []:      # tests: reproduce another build's table order
            self.ref(r)
        self.warnings: list[str] = []
        self.images: list[Asset] = []
        self._img_names: set[str] = set()
        self.sprite_frames: dict = {}
        self._props_cache: dict[tuple[str, str], list[Prop]] = {}

    # objref table
    def ref(self, s: str) -> int:
        i = self._refidx.get(s)
        if i is None:
            i = self._refidx[s] = len(self.refs)
            self.refs.append(s)
        return i

    def addon(self, kind: str, aid: str):
        store = self.cat.plugins if kind == "plugin" else self.cat.behaviors
        a = store.get(aid)
        if a is None:
            raise CompileError(f"The {kind} '{aid}' is not in your Construct 2 install "
                               f"(exporters/html5/{kind}s). Install it to preview or export.")
        return a

    def props(self, kind: str, aid: str) -> list[Prop]:
        key = (kind, aid)
        if key not in self._props_cache:
            a = self.addon(kind, aid)
            f = Path(a.settings["_dir"]) / "edittime.js"
            self._props_cache[key] = parse_properties(f.read_text(encoding="utf-8", errors="replace"))
        return self._props_cache[key]

    def prop_values(self, kind: str, aid: str, el: ET.Element | None) -> list:
        """Property values in edittime order, typed like the runtime expects."""
        vals = []
        given = {}
        if el is not None:
            for c in el:
                given[c.tag] = c.text or ""
        for p in self.props(kind, aid):
            if p.kind in ("ept_link", "ept_section"):
                continue
            raw = given.get(tag_of(p.name))
            if p.kind == "ept_combo":
                text = raw if raw is not None else (p.default if isinstance(p.default, str) else None)
                if text is not None and text in p.options:
                    vals.append(p.options.index(text))
                elif isinstance(p.default, int):
                    vals.append(p.default)
                else:
                    low = [o.lower() for o in p.options]
                    vals.append(low.index(text.lower()) if text and text.lower() in low else 0)
            elif p.kind in ("ept_integer", "ept_float"):
                vals.append(_num(raw, p.default if isinstance(p.default, (int, float)) else 0) if raw is not None
                            else (p.default if isinstance(p.default, (int, float)) else 0))
            elif p.kind == "ept_color":
                if raw is not None:
                    rgb = [int(_num(x)) for x in raw.split(",")[:3]]
                else:
                    rgb = list(p.default) if isinstance(p.default, tuple) else [0, 0, 0]
                vals.append(f"rgb({rgb[0]},{rgb[1]},{rgb[2]})")
            elif p.kind == "ept_font":
                vals.append(c2_font_to_css(raw if raw is not None else (p.default or "Arial,-16")))
            else:
                vals.append(raw if raw is not None else (p.default if isinstance(p.default, str) else str(p.default)))
        return vals

    # ---- types -------------------------------------------------------------------------------------
    def compile(self) -> Build:
        c2 = self.c2
        self.types: list[ObjectType | Family] = list(c2.object_types()) + list(c2.families())
        self.type_index = {t.name.lower(): i for i, t in enumerate(self.types)}
        self.families_of: dict[str, list[Family]] = {}
        for f in c2.families():
            for m in f.members:
                self.families_of.setdefault(m, []).append(f)

        plugin_ids = sorted({t.plugin for t in self.types if t.plugin})
        beh_ids = sorted({bid for t in self.types for _, bid in self.own_behaviors(t)})
        for pid in plugin_ids:
            self.ref(f"cr.plugins_.{pid}")
        for bid in beh_ids:
            self.ref(f"cr.behaviors.{bid}")

        plugins = sorted((self.plugin_entry(pid) for pid in plugin_ids), key=lambda e: e[0])
        types = [self.type_entry(i, t) for i, t in enumerate(self.types)]
        families = [[self.type_index[f.name.lower()]] + [self.type_index[m.lower()] for m in f.members
                                                          if m.lower() in self.type_index]
                    for f in c2.families()]
        uids = [int(u) for lay in c2.layouts() for u in (i.get("uid") for i in lay.el.iter("instance"))
                if u and u.isdigit()]
        gi = c2.root.find("global-instances")
        uids += [int(g.get("uid")) for g in (gi if gi is not None else []) if (g.get("uid") or "").isdigit()]
        self.next_uid = max(uids) + 1 if uids else 0
        layouts = [self.layout_entry(l) for l in c2.layouts()]
        sheets = [self.sheet_entry(s) for s in c2.event_sheets()]
        media, audio_preload = self.media()
        files = self.project_files()
        st = self.settings()
        root = c2.root
        first = self.first_layout or child_text(root, "first-layout") or (layouts[0][0] if layouts else "")
        name = child_text(root, "name", "New project")
        pm = [
            None if self.rename_types else name,
            first, plugins, types, families, layouts, sheets,
            audio_preload,
            "media/" if self.export else "",
            child_text(root, "pixel-rounding", "0") == "1",
            *c2.window_size,
            st["fullscreen"], st["webgl"], st["linear"], st["clear"],
            child_text(root, "version", "1"),
            st["highdpi"],
            child_text(root, "use-loader-layout", "0") == "1" and not self.first_layout_is_override(),
            st["loader"], st["orient"],
            self.next_uid,
            st["pause"], st["fsquality"], st["downscale"], st["preload"],
            name,
            st["fronttoback"],
            self.containers(),
        ]
        if self.rename_types:
            for i, t in enumerate(types):
                t[0] = f"t{i}"
        deps = []
        for pid in plugin_ids:
            dep = self.addon("plugin", pid).settings.get("dependency", "")
            deps += [d.strip() for d in dep.split(";") if d.strip()]
        return Build({"project": pm}, self.refs, plugin_ids, beh_ids, self.images, media, files, deps, self.warnings,
                     self.sprite_frames)

    def first_layout_is_override(self) -> bool:
        return False

    def own_behaviors(self, t) -> list[tuple[str, str]]:
        bs = t.el.find("behaviors")
        out = []
        for bt in (bs if bs is not None else []):
            b = bt.find("behavior")
            out.append((bt.get("name", ""), b.get("id", "") if b is not None else ""))
        return out

    def all_behaviors(self, t) -> list[tuple[str, str]]:
        """Family behaviors first (in family order), then the type's own."""
        out = []
        if isinstance(t, ObjectType):
            for f in self.families_of.get(t.name, []):
                out += self.own_behaviors(f)
        return out + self.own_behaviors(t)

    def own_vars(self, t) -> list[ET.Element]:
        iv = t.el.find("instance-variables")
        return list(iv) if iv is not None else []

    def all_vars(self, t) -> list[ET.Element]:
        out = []
        if isinstance(t, ObjectType):
            for f in self.families_of.get(t.name, []):
                out += self.own_vars(f)
        return out + self.own_vars(t)

    def plugin_entry(self, pid: str) -> list:
        a = self.addon("plugin", pid)
        from ..model.aces import flags_value
        fl = flags_value(a.settings.get("flags")) or 0
        world = a.settings.get("type", "object").strip().lower() == "world"
        rot = a.settings.get("rotatable", "false").strip().lower() == "true"
        return [self.ref(f"cr.plugins_.{pid}"), bool(fl & 1), world, bool(fl & 4), bool(fl & 8), bool(fl & 16),
                bool(fl & 32), bool(fl & 256), bool(fl & 1024), bool(fl & 2048)]

    def type_entry(self, i: int, t) -> list:
        is_fam = isinstance(t, Family)
        pid = t.plugin
        a = self.addon("plugin", pid)
        from ..model.aces import flags_value
        fl = flags_value(a.settings.get("flags")) or 0
        texture = None
        anims = None
        if not is_fam:
            if fl & 128:          # pf_animations
                anims = [self.animation_entry(t, an) for an in t.animations()]
            elif fl & 2:          # pf_texture
                tp = t.texture_path()
                if tp:
                    texture = [self.image(tp, t.name.lower()), len(self.proj.files[tp]), 0]
        behs = [[n, self.ref(f"cr.behaviors.{bid}"), _sid(self._beh_sid(t, n), f"beh:{t.name}:{n}")]
                for n, bid in self.own_behaviors(t)]
        global_ = (not is_fam) and t.el.get("global") == "1"
        props14 = None
        if not is_fam and fl & 1:
            gi = self._global_instance(t.name)
            props14 = self.prop_values("plugin", pid, gi.find("properties") if gi is not None else None)
        effects = [[(e.find("effect").get("id", "") if e.find("effect") is not None else ""), e.get("name", "")]
                   for e in self.effect_types(t)]
        return [t.name, self.ref(f"cr.plugins_.{pid}"), is_fam, [_sid(v.get("sid")) for v in self.all_vars(t)],
                len(self.own_behaviors(t)), len(effects), texture, anims, behs, global_, False,
                _sid(t.el.get("sid"), f"type:{t.name}"), effects, None, props14] if props14 is not None else \
            [t.name, self.ref(f"cr.plugins_.{pid}"), is_fam, [_sid(v.get("sid")) for v in self.all_vars(t)],
             len(self.own_behaviors(t)), len(effects), texture, anims, behs, global_, False,
             _sid(t.el.get("sid"), f"type:{t.name}"), effects, None]

    def effect_types(self, t) -> list:
        fx = t.el.find("effects")
        return [e for e in fx if e.tag == "effect-type"] if fx is not None else []

    def all_effect_types(self, t) -> list:
        """Family effects first, then the type's own: the order the runtime gives instances."""
        out = []
        if isinstance(t, ObjectType):
            for f in self.families_of.get(t.name, []):
                out += self.effect_types(f)
        return out + self.effect_types(t)

    def fx_values(self, et: ET.Element, ei: ET.Element | None) -> list:
        """Shader parameter values of one effect: stored ones, else the effect's defaults.
        Construct 2 stores them like the runtime uses them (percent as 0-1)."""
        x = et.find("effect")
        eid = x.get("id", "") if x is not None else ""
        stored = {}
        pe = ei.find("parameters") if ei is not None else None
        for c in (pe if pe is not None else []):
            stored[c.tag] = _num((c.text or "0").strip())
        d = (getattr(self.cat, "effects", {}) or {}).get(eid)
        if d is not None:
            return [stored.get(p.uniform, p.initial) for p in d.params]
        return [stored[k] for k in sorted(stored)]

    def fx_entries(self, owner: ET.Element) -> list:
        """[id, name, params] of a layer's or layout's effects."""
        fx = owner.find("effects")
        out = []
        for et in (fx if fx is not None else []):
            if et.tag != "effect-type":
                continue
            x = et.find("effect")
            out.append([x.get("id", "") if x is not None else "", et.get("name", ""),
                        self.fx_values(et, et.find("effect-instance"))])
        return out

    def instance_fx(self, t, inst: ET.Element) -> list:
        eis = {c.get("type"): c for c in inst.iter("effect-instance")}
        return [self.fx_values(et, eis.get(et.get("name"))) for et in self.all_effect_types(t)]

    def _beh_sid(self, t, name: str) -> str:
        for bt in t.el.iter("behavior-type"):
            if bt.get("name") == name:
                return bt.get("sid", "0")
        return "0"

    def _global_instance(self, name: str) -> ET.Element | None:
        gi = self.c2.root.find("global-instances")
        for g in (gi if gi is not None else []):
            if g.get("type") == name:
                return g
        return None

    def image(self, src: str, stem: str) -> str:
        base = re.sub(r"[^a-z0-9_-]+", "", stem.lower().replace(" ", "")) or "image"
        name = f"{base}.png"
        n = 1
        while name in self._img_names:
            n += 1
            name = f"{base}-{n}.png"
        self._img_names.add(name)
        out = ("images/" if self.export else "") + name
        self.images.append(Asset(src, out))
        return out

    def animation_entry(self, t: ObjectType, an) -> list:
        frames = an.frames
        el = an.el
        out_frames = []
        count = len(frames) or int(_num(el.get("framecount"), 1))
        for i in range(count):
            fe = frames[i] if i < len(frames) else None
            src = an.frame_path(i)
            if not self.proj.has(src):
                self.warnings.append(f"{t.name}: missing image for animation '{an.name}' frame {i}")
                continue
            data = self.proj.files[src]
            name = self.image(src, f"{t.name}-{an.name}-{i:03d}")
            hx = _num(fe.get("hotspotX"), 0.5) if fe is not None else 0.5
            hy = _num(fe.get("hotspotY"), 0.5) if fe is not None else 0.5
            pts = []
            poly = []
            if fe is not None:
                for ip in fe.iter("image-point"):
                    pts.append([ip.get("name", ""), _num(ip.get("x")), _num(ip.get("y"))])
                cp = fe.find("collision-poly")
                if cp is not None:
                    xy = [(_num(p.get("x")), _num(p.get("y"))) for p in cp.findall("point")]
                    if xy and set(xy) != {(0, 0), (1, 0), (1, 1), (0, 1)}:
                        for x, y in xy:
                            poly += [x - hx, y - hy]
            out_frames.append([name, len(data), 0, 0, 0, 0, _num(fe.get("duration"), 1) if fe is not None else 1,
                               hx, hy, pts, poly, 0])
            if self.export and t.plugin == "Sprite":
                self.sprite_frames.setdefault(t.name, []).append((out_frames[-1], src))
        return [an.name, _num(el.get("speed"), 5), el.get("loop") == "1", int(_num(el.get("repeatcount"), 1)),
                int(_num(el.get("repeatto"), 0)), el.get("pingpong") == "1", _sid(el.get("sid"), f"anim:{t.name}:{an.name}"),
                out_frames]

    def containers(self) -> list:
        out = []
        for t in self.types:
            c = t.el.find("container")
            if c is not None:
                idx = [self.type_index[t.name.lower()]] + [self.type_index[m.text.lower()] for m in c
                                                          if (m.text or "").lower() in self.type_index]
                if sorted(idx) not in [sorted(x) for x in out]:
                    out.append(idx)
        return out

    # ---- layouts -----------------------------------------------------------------------------------
    def layout_entry(self, lay) -> list:
        el = lay.el
        layers = []
        for i, ly in enumerate(el.find("layers") if el.find("layers") is not None else []):
            layers.append(self.layer_entry(i, ly))
        nonworld = []
        nw = el.find("nonworld-instances")
        for inst in (nw if nw is not None else []):
            e = self.instance_entry(inst, world=False)
            if e is not None:
                nonworld.append(e)
        w, h = lay.size
        return [lay.name, _num(w), _num(h), child_text(el, "unbounded-scrolling", "0") == "1",
                child_text(el, "event-sheet") or None, _sid(el.get("sid") or child_text(el, "sid"), f"layout:{lay.name}"),
                layers, nonworld, self.fx_entries(el)]

    def layer_entry(self, i: int, ly: ET.Element) -> list:
        bg = [int(_num(x)) for x in (child_text(ly, "background-color", "255,255,255").split(",") + ["255"] * 3)[:3]]
        par = ly.find("parallax")
        px = _num(child_text(par, "x", "1"), 1) if par is not None else 1
        py = _num(child_text(par, "y", "1"), 1) if par is not None else 1
        insts = []
        ie = ly.find("instances")
        for inst in (ie if ie is not None else []):
            e = self.instance_entry(inst, world=True)
            if e is not None:
                insts.append(e)
        blend = child_text(ly, "blend-mode", "0").strip().lower()      # a number (older files: a name)
        blend = BLEND.index(blend) if blend in BLEND else int(_num(blend))
        fallback = int(_num(child_text(ly, "effect-fallback", "0")))
        if not 0 <= fallback <= len(BLEND):             # 0-10 blend modes, 11 'destroy'
            fallback = 0                                # some files hold garbage here
        zoom = child_text(ly, "zoom-rate") or child_text(ly, "scale-rate") or "1"
        return [ly.get("name", f"Layer {i}"), i, _sid(ly.get("sid") or child_text(ly, "sid"), f"layer:{id(ly)}"),
                child_text(ly, "initially-visible", "1") == "1", bg, child_text(ly, "transparent", "0") == "1",
                px, py, _num(child_text(ly, "opacity", "1"), 1), child_text(ly, "force-own-texture", "0") == "1",
                child_text(ly, "use-render-cells", "0") == "1", _num(zoom, 1),
                blend if 0 <= blend < len(BLEND) else 0, fallback, insts, self.fx_entries(ly)]

    def instance_entry(self, inst: ET.Element, world: bool) -> list | None:
        tname = inst.get("type", "")
        ti = self.type_index.get(tname.lower())
        if ti is None:
            self.warnings.append(f"Instance of unknown object type '{tname}' skipped")
            return None
        t = self.types[ti]
        uid = inst.get("uid")
        if uid is None:
            uid = self.next_uid
            self.next_uid += 1
        props_el = inst.find("properties")
        pvals = self.prop_values("plugin", t.plugin, props_el)
        # instance variables: family vars first, then own; values typed by the variable type
        given = {}
        ive = inst.find("instance-variables")
        for c in (ive if ive is not None else []):
            given[c.tag] = c.text or ""
        ivs = []
        for v in self.all_vars(t):
            raw = given.get(v.get("name", ""), None)
            vt = v.get("type", "number")
            if vt == "string" or vt == "text":
                val = raw if raw is not None else ""
            elif vt == "boolean":
                val = 1 if (raw or "").lower() in ("true", "1") else 0
            else:
                val = _num(raw, 0)
            ivs.append([val] if self.export else [val, v.get("name", "")])
        # behavior properties
        bprops = []
        bie = {b.get("type"): b for b in inst.iter("behavior-instance")}
        for bname, bid in self.all_behaviors(t):
            b = bie.get(bname)
            bprops.append(self.prop_values("behavior", bid, b.find("properties") if b is not None else None))
        if not world:
            return [None, ti, int(uid), ivs, bprops, pvals]
        w = inst.find("world")
        g = (lambda k, d=0: _num(child_text(w, k, str(d)), d)) if w is not None else (lambda k, d=0: d)
        hx, hy = self.hotspot(t, inst, props_el)
        if w is not None and w.find("hotspotX") is not None:
            hx, hy = g("hotspotX", hx), g("hotspotY", hy)
        blend = 0
        if props_el is not None:
            eff = (child_text(props_el, "effect") or child_text(props_el, "blend-mode") or "").lower()
            if eff in BLEND:
                blend = BLEND.index(eff)
        if inst.find("blend-mode") is not None:
            blend = int(_num(child_text(inst, "blend-mode", "0")))
        fallback = int(_num(child_text(inst, "effect-fallback", "0")))
        angle = g("angle", 0)
        wm = [g("x"), g("y"), g("z"), g("width", 0), g("height", 0), g("depth"),
              angle, g("opacity", 1), hx, hy, blend, fallback, self.instance_fx(t, inst)]  # angle is in radians
        if t.plugin == "Tilemap":
            tm = self._tilemap(inst)
            if tm is not None:
                wm.append(tm)
        return [wm, ti, int(uid), ivs, bprops, pvals]

    def hotspot(self, t, inst, props_el) -> tuple[float, float]:
        if isinstance(t, ObjectType):
            anims = t.animations()
            if anims:
                fr = anims[0].frames
                if fr:
                    return _num(fr[0].get("hotspotX"), 0.5), _num(fr[0].get("hotspotY"), 0.5)
                return 0.5, 0.5
        if props_el is not None:
            hs = child_text(props_el, "hotspot", "").lower()
            if hs in HOTSPOTS:
                return HOTSPOTS[hs]
        return 0, 0

    def _tilemap(self, inst):
        return None   # Tilemap data is not supported yet

    # ---- media -------------------------------------------------------------------------------------
    def listed(self, folder: str) -> list[str]:
        """File names listed in the project's sounds/music/files folder (recursively)."""
        f = self.c2.root.find(folder)
        return [e.get("name", "") for e in f.iter("file")] if f is not None else []

    def locate(self, name: str, folders: tuple[str, ...]) -> str | None:
        """Where a listed file physically is (a .capx keeps everything under Files/)."""
        low = {r.lower(): r for r in self.proj.files}
        for d in folders:
            r = low.get(f"{d}/{name}".lower())
            if r:
                return r
        return None

    def media(self) -> tuple[list[Asset], list]:
        out, preload = [], []
        for folder, sub in (("sounds-folder", "Sounds"), ("music-folder", "Music")):
            for name in self.listed(folder):
                rel = self.locate(name, (sub, "Files", "Sounds", "Music"))
                if rel is None:
                    self.warnings.append(f"Missing audio file '{name}'")
                    continue
                out.append(Asset(rel, ("media/" if self.export else "") + name.lower()))
                if sub == "Sounds" and name.lower().endswith(".ogg"):
                    preload.append([name.lower(), len(self.proj.files[rel])])
        return out, preload

    def project_files(self) -> list[Asset]:
        out = []
        for name in self.listed("files-folder"):
            rel = self.locate(name, ("Files",)) or next((r for r in self.proj.files
                                                         if r.lower().endswith("/" + name.lower()) and r.startswith("Files/")), None)
            if rel is not None:
                out.append(Asset(rel, name))
        return out

    def is_music(self, name: str) -> bool:
        stems = {Path(n).stem.lower() for n in self.listed("music-folder")}
        return name.lower() in stems

    def settings(self) -> dict:
        cs = {p.get("name"): (p.text or "") for p in self.c2.root.iter("prop")}

        def pick(name, options, default):
            v = cs.get(name)
            return options.get(v, default) if v is not None else default
        return {
            "fullscreen": pick("Fullscreen in browser", {"Off": 0, "No": 0, "Crop": 1, "Scale inner": 2, "Scale outer": 3,
                                                         "Letterbox scale": 4, "Letterbox integer scale": 5}, 0),
            "webgl": pick("Enable WebGL", {"On": True, "Off": False}, True),
            "linear": pick("Sampling", {"Linear": True, "Point": False}, True),
            "clear": pick("Clear background", {"Yes": True, "No": False}, True),
            "highdpi": pick("Use high-DPI display", {"Yes": True, "No": False}, True),
            "loader": pick("Loader style", {"Progress bar & logo": 0, "Progress bar only": 1, "Percentage text": 2,
                                            "Nothing": 3, "Construct 2 splash": 4}, 4),
            "orient": pick("Orientations", {"Any": 0, "Portrait": 1, "Landscape": 2}, 0),
            "pause": pick("Pause on unfocus", {"Yes": True, "No": False}, False),
            "fsquality": pick("Fullscreen scaling", {"High quality": True, "Low quality": False}, True),
            "downscale": pick("Downscaling", {"Low quality": 0, "Medium quality": 1, "High quality": 2}, 1),
            "preload": pick("Preload sounds", {"Yes": True, "No": False}, True),
            "fronttoback": pick("Front-to-back renderer", {"Yes": 1, "No": 0, "On": 1, "Off": 0}, 0),
        }

    # ---- events ------------------------------------------------------------------------------------
    def sheet_entry(self, es) -> list:
        self.sheet_name = es.name
        self.scopes: list[dict[str, str]] = [self._globals()]
        self.evno = 0
        return [es.name, self.events(es.events)]

    def _globals(self) -> dict[str, str]:
        names = {}
        for es in self.c2.event_sheets():
            for v in es.events.findall("variable"):
                names[v.get("name", "").lower()] = v.get("name", "")
        return names

    def events(self, container: ET.Element) -> list:
        out = []
        self.scopes.append({})
        for el in container:
            if el.get("disabled") == "1":
                if el.tag == "event-block":
                    self.evno += 1 + sum(1 for _ in el.iter("event-block")) - 1
                continue
            if el.tag == "variable":
                self.scopes[-1][el.get("name", "").lower()] = el.get("name", "")
                vt = el.get("type", "number")
                val = el.text or ""
                out.append([1, el.get("name", ""), 1 if vt == "text" else 0, val if vt == "text" else _num(val, 0),
                            el.get("static") == "1", el.get("constant") == "1", _sid(el.get("sid")), False])
            elif el.tag == "include":
                out.append([2, el.text or "", False])
            elif el.tag == "event-block":
                out.append(self.block(el))
            elif el.tag == "event-group":
                out.append(self.group(el))
        self.scopes.pop()
        return out

    def _display(self, number: int, breakable: bool = True):
        return None if self.export else [False, number, breakable]

    def group(self, el: ET.Element) -> list:
        title = el.get("title", "")
        sid = _sid(el.get("sid"))
        cond = [-1, self.ref("cr.system_object.prototype.cnds.IsGroupActive"), None, 0, False, False, False, sid,
                False, [[1, [2, title]]]]
        inner = el.find("sub-events")
        subs = self.events(inner if inner is not None else ET.Element("x"))
        return [0, [el.get("inactive") != "1", title], False, self._display(0, False), sid, [cond], [], subs]

    def block(self, el: ET.Element) -> list:
        self.evno += 1
        number = self.evno
        self.cur_event = number
        conds = []
        ce = el.find("conditions")
        for c in (ce if ce is not None else []):
            if c.tag == "condition" and c.get("disabled") != "1":
                conds.append(self.condition(c))
        acts = []
        ae = el.find("actions")
        subs_el = el.find("sub-events")
        # local variables in sub-events are in scope for this block's actions too
        self.scopes.append({v.get("name", "").lower(): v.get("name", "")
                            for v in (subs_el.findall("variable") if subs_el is not None else [])})
        for a in (ae if ae is not None else []):
            if a.tag == "action" and a.get("disabled") != "1":
                acts.append(self.action(a))
        self.scopes.pop()
        # an "or" block with a single condition is an ordinary block (as Construct 2 compiles it)
        entry = [0, None, el.get("any") == "1" and len(conds) > 1, self._display(number), _sid(el.get("sid")),
                 conds, acts]
        if subs_el is not None and len(subs_el):
            entry.append(self.events(subs_el))
        return entry

    def _type_of(self, el: ET.Element) -> int:
        t = el.get("type", "")
        if t == "System":
            return -1
        i = self.type_index.get(t.lower())
        if i is None:
            raise self.err(el, f"unknown object '{t}'")
        return i

    def err(self, el: ET.Element, msg: str) -> CompileError:
        return CompileError(f"Event sheet '{self.sheet_name}', event {getattr(self, 'cur_event', '?')}: "
                            f"{el.get('type', '')} '{el.get('name', '')}': {msg}")

    def _ace(self, el: ET.Element, kind: str):
        """(objref string, ace definition or BAce, behavior id) for a condition/action."""
        typ, beh = el.get("type", ""), el.get("behavior")
        iid = int(el.get("id", "0"))
        store = "cnds" if kind == "condition" else "acts"
        if typ == "System":
            b = B.get("System", kind, iid)
            if b is None:
                raise self.err(el, "this System condition/action is not supported yet")
            return f"cr.system_object.prototype.{store}.{b.script}", b, None
        t = self.types[self._type_of(el)]
        if beh:
            bid = next((i for n, i in self.all_behaviors(t) if n == beh), None)
            if bid is None:
                raise self.err(el, f"unknown behavior '{beh}'")
            a = self.addon("behavior", bid)
            d = (a.conditions if kind == "condition" else a.actions).get(iid)
            if d is None:
                raise self.err(el, f"'{bid}' has no {kind} {iid} in your install")
            return f"cr.behaviors.{bid}.prototype.{store}.{d.script}", d, bid
        if iid < 0:
            b = B.get("common", kind, iid)
            if b is None:
                raise self.err(el, "this common condition/action is not supported yet")
            return f"cr.plugins_.{t.plugin}.prototype.{store}.{b.script}", b, None
        a = self.addon("plugin", t.plugin)
        d = (a.conditions if kind == "condition" else a.actions).get(iid)
        if d is None:
            raise self.err(el, f"'{t.plugin}' has no {kind} {iid} in your install")
        return f"cr.plugins_.{t.plugin}.prototype.{store}.{d.script}", d, None

    def condition(self, el: ET.Element) -> list:
        ref, d, bid = self._ace(el, "condition")
        if isinstance(d, B.BAce):
            trig = 1 if d.trigger else 0
            looping, static = d.looping, d.static
            pdefs = [(p.kind, p.options) for p in d.params]
        else:
            fl = d.flags
            trig = 2 if "cf_fast_trigger" in fl else (1 if "cf_trigger" in fl else 0)
            looping, static = "cf_looping" in fl, "cf_static" in fl
            pdefs = [(p.kind, p.options) for p in d.params]
        ti = self._type_of(el)
        entry = [ti, self.ref(ref), el.get("behavior") or None, trig, looping, el.get("inverted") == "1", static,
                 _sid(el.get("sid")), False]
        params = self.params(el, pdefs, ti)
        if params:
            entry.append(params)
        return entry

    def action(self, el: ET.Element) -> list:
        ref, d, bid = self._ace(el, "action")
        pdefs = [(p.kind, p.options) for p in d.params]
        ti = self._type_of(el)
        entry = [ti, self.ref(ref), el.get("behavior") or None, _sid(el.get("sid")), False]
        params = self.params(el, pdefs, ti)
        if params:
            entry.append(params)
        return entry

    # parameters
    def params(self, el: ET.Element, pdefs: list, ti: int) -> list:
        pels = el.findall("param")
        out = []
        i = 0
        while i < len(pels):
            kind = pdefs[i][0] if i < len(pdefs) else "any"
            if kind == "variadic":
                vals = [v for p in pels[i:] for v in (p.text or "").split("{###}")]   # C2 joins them with {###}
                sub = [13] + [[7, self.exp(v, el, ti)] for v in vals if v.strip()]
                out.append(sub)
                break
            out.append(self.param(kind, pels[i].text or "", el, ti))
            i += 1
        return out

    def param(self, kind: str, raw: str, el: ET.Element, ti: int) -> list:
        if kind in ("number", "ease"):
            return [0, self.exp(raw, el, ti)]
        if kind in ("string", "animation", "group"):
            return [1, self.exp(raw, el, ti)]
        if kind in ("any",):
            return [7, self.exp(raw, el, ti)]
        if kind == "layer":
            return [5, self.exp(raw, el, ti)]
        if kind in ("combo", "cmp"):
            return [3 if kind == "combo" else 8, int(_num(raw, 0))]
        if kind == "object":
            i = self.type_index.get(raw.lower())
            if i is None:
                raise self.err(el, f"unknown object '{raw}'")
            return [4, i]
        if kind == "layout":
            if self.c2.layout(raw) is None:
                raise self.err(el, f"unknown layout '{raw}'")
            return [6, self.c2.layout(raw).name]
        if kind == "key":
            m = re.match(r"\s*(\d+)", raw)
            return [9, int(m.group(1)) if m else 0]
        if kind in ("instancevar", "instvar"):
            t = self.types[ti] if ti >= 0 else None
            names = [v.get("name", "").lower() for v in self.all_vars(t)] if t is not None else []
            if raw.lower() not in names:
                raise self.err(el, f"unknown instance variable '{raw}'")
            return [10, names.index(raw.lower())]
        if kind == "variable":
            return [11, self.event_var(raw) or raw]
        if kind == "audio":
            return [2, [raw.lower(), self.is_music(raw)]]
        if kind == "file":
            return [12, raw]
        if kind == "objinstvar":
            o, _, v = raw.partition("|")
            oi = self.type_index.get(o.lower())
            names = [x.get("name", "").lower() for x in self.all_vars(self.types[oi])] if oi is not None else []
            return [10, names.index(v.lower()) if v.lower() in names else 0]
        return [7, self.exp(raw, el, ti)]

    def exp(self, src: str, el: ET.Element, ti: int):
        if not src.strip():
            return [0, 0]
        try:
            return E.parse(src, self, ti if ti >= 0 else None)
        except E.ExprError as e:
            raise self.err(el, str(e)) from None

    # ---- E.Resolver --------------------------------------------------------------------------------
    def system_exp(self, name: str, nargs: int):
        n = name.lower()
        if n not in self._sysexps():
            return None
        # like Construct 2: ES3 reserved words go in brackets
        return self.ref(f'cr.system_object.prototype.exps["{n}"]' if n in ("int", "float") else
                        f"cr.system_object.prototype.exps.{n}")

    def _sysexps(self) -> set[str]:
        if not hasattr(self, "_sysexp_names"):
            f = Path(self.cat.root) / "exporters" / "html5" / "system.js" if self.cat.root else None
            src = f.read_text(encoding="utf-8", errors="replace") if f and f.is_file() else ""
            self._sysexp_names = {(m.group(1) or m.group(2)).lower() for m in re.finditer(
                r'SysExps\.prototype(?:\.(\w+)|\["(\w+)"\])\s*=\s*function', src)}
        return self._sysexp_names

    def event_var(self, name: str):
        """Canonical (declared) name of an event variable in scope, else None."""
        n = name.lower()
        for s in reversed(self.scopes):
            if n in s:
                return s[n]
        return None

    def object_type(self, name: str):
        return self.type_index.get(name.lower())

    def instance_var(self, ti: int, name: str):
        vs = self.all_vars(self.types[ti])
        for i, v in enumerate(vs):
            if v.get("name", "").lower() == name.lower():
                return i, v.get("type") in ("string", "text")
        return None

    def behavior(self, ti: int, name: str):
        for n, _ in self.all_behaviors(self.types[ti]):
            if n.lower() == name.lower():
                return n
        return None

    _COMMON_EXPS = {"x": ("X", 4), "y": ("Y", 4), "width": ("Width", 8), "height": ("Height", 8),
                    "bboxleft": ("BBoxLeft", 4), "bboxtop": ("BBoxTop", 4), "bboxright": ("BBoxRight", 4),
                    "bboxbottom": ("BBoxBottom", 4), "angle": ("Angle", 16), "opacity": ("Opacity", 32),
                    "layername": ("LayerName", 256), "layernumber": ("LayerNumber", 256), "zindex": ("ZIndex", 256),
                    "count": ("Count", 0), "pickedcount": ("PickedCount", 0), "uid": ("UID", 0), "iid": ("IID", 0),
                    "asjson": ("AsJSON", 0), "dt": ("dt", 0)}

    def object_exp(self, ti: int, name: str):
        t = self.types[ti]
        a = self.addon("plugin", t.plugin)
        for d in a.expressions.values():
            if d.display.lower() == name.lower():
                return self.ref(f"cr.plugins_.{t.plugin}.prototype.exps.{d.display}"), "ef_return_string" in d.flags
        c = self._COMMON_EXPS.get(name.lower())
        if c is not None:
            return self.ref(f"cr.plugins_.{t.plugin}.prototype.exps.{c[0]}"), c[0] in ("LayerName", "AsJSON")
        return None

    def behavior_exp(self, ti: int, beh: str, name: str):
        t = self.types[ti]
        bid = next((i for n, i in self.all_behaviors(t) if n == beh), None)
        if bid is None:
            return None
        a = self.addon("behavior", bid)
        for d in a.expressions.values():
            if d.display.lower() == name.lower():
                return self.ref(f"cr.behaviors.{bid}.prototype.exps.{d.display}"), "ef_return_string" in d.flags
        return None


def objrefs_js(refs: list[str]) -> str:
    return "\ufeff\ncr.getObjectRefTable = function () { return [\n\t" + ",\n\t".join(refs) + "\n];};\n"


def data_js(build: Build) -> str:
    return "\ufeff" + json.dumps(build.data, ensure_ascii=False, separators=(",", ":"))
