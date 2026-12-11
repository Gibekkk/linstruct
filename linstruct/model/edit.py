"""Structural project edits: object types, families, instance variables, behaviors, layouts,
event sheets, layers, folders, project files and sprite animations.

Every function works by name on a C2Project and keeps the whole project consistent the way
Construct 2 does: renaming an object renames it in every layout and event (including inside
expressions), deleting one removes its instances and the conditions/actions that use it, and so
on. Run them inside `ProjectEdit` (ui/context.py) so each call is a single undo step.
"""
from __future__ import annotations

import copy
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

from . import builtin_aces as B
from .aces import Catalog, flags_value
from .c2 import C2Project, fmt_num, new_sid, proj_sids
from .xmlio import child_text, set_child_text


class EditError(Exception):
    pass


RESERVED = {"system", "self"}
NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
EXPR_KINDS = {"number", "ease", "string", "animation", "group", "any", "layer"}


# ---- small helpers ----------------------------------------------------------------------------

def check_name(name: str, what: str = "name") -> str:
    name = (name or "").strip()
    if not name:
        raise EditError(f"The {what} can't be empty.")
    if not NAME_RE.match(name) or name.isdigit():
        raise EditError(f"'{name}' is not a valid {what}: use letters, digits and _ only.")
    if name.lower() in RESERVED:
        raise EditError(f"'{name}' is reserved.")
    return name


def check_file_name(name: str, what: str) -> str:
    name = (name or "").strip()
    if not name or any(c in name for c in '\\/:*?"<>|'):
        raise EditError(f"'{name}' is not a valid {what} name.")
    return name


def type_names(c2: C2Project) -> list[str]:
    return [t.name for t in c2.object_types()] + [f.name for f in c2.families()]


def unique_name(existing, base: str) -> str:
    low = {n.lower() for n in existing}
    if base.lower() not in low:
        return base
    m = re.match(r"^(.*?)(\d+)$", base)
    stem, n = (m.group(1), int(m.group(2))) if m else (base, 1)
    while True:
        n += 1
        cand = f"{stem}{n}"
        if cand.lower() not in low:
            return cand


def _sid(c2: C2Project, used: set[str]) -> str:
    s = new_sid()
    while s in used:
        s = new_sid()
    used.add(s)
    return s


def type_el(c2: C2Project, name: str) -> ET.Element | None:
    """The <object-type> or <family> element called `name` (case-insensitive)."""
    low = name.lower()
    for t in c2.object_types():
        if t.name.lower() == low:
            return t.el
    for f in c2.families():
        if f.name.lower() == low:
            return f.el
    return None


def is_family(el: ET.Element) -> bool:
    return el.tag == "family"


def plugin_of(el: ET.Element) -> str:
    if is_family(el):
        return el.get("plugin-id", "")
    p = el.find("plugin")
    return p.get("id", "") if p is not None else ""


def families_of(c2: C2Project, type_name: str) -> list[ET.Element]:
    low = type_name.lower()
    return [f.el for f in c2.families() if low in (m.lower() for m in f.members)]


def members_of(fam: ET.Element) -> list[str]:
    m = fam.find("members")
    return [c.text or "" for c in m] if m is not None else []


def _insert_ordered(parent: ET.Element, child: ET.Element, order: list[str]) -> None:
    """Insert `child` before the first sibling that comes after it in Construct 2's element order."""
    pos = order.index(child.tag) if child.tag in order else len(order)
    for i, c in enumerate(parent):
        if c.tag in order and order.index(c.tag) > pos:
            parent.insert(i, child)
            return
    parent.append(child)


def _child(parent: ET.Element, tag: str, order: list[str]) -> ET.Element:
    el = parent.find(tag)
    if el is None:
        el = ET.Element(tag)
        _insert_ordered(parent, el, order)
    return el


TYPE_ORDER = ["plugin", "instance-variables", "behaviors", "container", "effects", "animation-folder", "texture"]
FAMILY_ORDER = ["members", "instance-variables", "behaviors", "effects"]
INSTANCE_ORDER = ["properties", "instance-variables", "behavior-instances", "effect-instances", "blend-mode",
                  "effect-fallback", "world"]
CAPROJ_ORDER = ["name", "description", "version", "author", "author-email", "author-website", "app-id",
                "unique-id", "saved-with-version", "used-plugins", "used-behaviors", "used-effects",
                "configurations", "window-size", "pixel-rounding", "preview-effects", "first-layout",
                "use-loader-layout", "configuration-settings", "object-folder", "families", "containers",
                "layout-folder", "event-folder", "global-instances", "sounds-folder", "music-folder",
                "files-folder"]


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    return 0, 0


def placeholder_png(w: int = 64, h: int = 64, rgba=(96, 140, 220, 255)) -> bytes:
    """A plain coloured PNG with a darker 2 px border (new sprites start with one, like C2)."""
    dark = tuple(max(0, c - 60) for c in rgba[:3]) + (255,)
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            c = dark if x < 2 or y < 2 or x >= w - 2 or y >= h - 2 else rgba
            row += bytes(c)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", raw) + chunk(b"IEND", b""))


# ---- addon metadata -----------------------------------------------------------------------------

def addon_props(cat: Catalog | None, kind: str, aid: str):
    """Edittime property list of a plugin/behavior (Prop objects), or [] without an install."""
    if cat is None:
        return []
    store = cat.plugins if kind == "plugin" else cat.behaviors
    a = store.get(aid)
    if a is None:
        return []
    from ..build.compiler import parse_properties
    f = Path(a.settings["_dir"]) / "edittime.js"
    try:
        return parse_properties(f.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return []


def install_of(cat: Catalog | None) -> str | None:
    """Root folder of the Construct 2 install a catalog was loaded from."""
    for store in ((cat.plugins, cat.behaviors) if cat is not None else ()):
        for a in store.values():
            if a.settings.get("_dir"):
                return str(Path(a.settings["_dir"]).parents[3])
    return None


def default_prop_xml(prop, install: str | None = None) -> str | None:
    """A property's default value as Construct 2 writes it in a layout file."""
    k, d = prop.kind, prop.default
    if k in ("ept_link", "ept_section"):
        return None
    if isinstance(d, str) and "\\" in d and install:      # a language-file string reference
        from .c2lang import lookup
        t = lookup(install, d)
        if t is not None:
            d = t
    if k == "ept_combo":
        if isinstance(d, int) and not isinstance(d, bool) and 0 <= d < len(prop.options):
            return prop.options[d]
        return d if isinstance(d, str) and d else (prop.options[0] if prop.options else "")
    if k == "ept_color":
        return ",".join(str(x) for x in d) if isinstance(d, tuple) else "0,0,0"
    if k in ("ept_integer", "ept_float"):
        try:
            return fmt_num(float(d))
        except (TypeError, ValueError):
            return "0"
    if k == "ept_font":
        parts = (d if isinstance(d, str) and d else "Arial,-16").split(",")
        parts += ["400", "0"][len(parts) - 2:] if len(parts) < 4 else []
        return ",".join(parts)
    return "" if d is None else str(d)


def properties_el(cat: Catalog | None, kind: str, aid: str) -> ET.Element:
    from ..build.compiler import tag_of
    el = ET.Element("properties")
    inst = install_of(cat)
    for p in addon_props(cat, kind, aid):
        v = default_prop_xml(p, inst)
        if v is not None:
            ET.SubElement(el, tag_of(p.name)).text = v
    return el


def _addon(cat: Catalog | None, kind: str, aid: str):
    if cat is None:
        return None
    return (cat.plugins if kind == "plugin" else cat.behaviors).get(aid)


def _used(c2: C2Project, cat: Catalog | None, kind: str, aid: str) -> None:
    """Make sure the plugin/behavior is listed in <used-plugins>/<used-behaviors>."""
    tag = "used-plugins" if kind == "plugin" else "used-behaviors"
    item = "plugin" if kind == "plugin" else "behavior"
    lst = _child(c2.root, tag, CAPROJ_ORDER)
    if any(c.get("id") == aid for c in lst):
        return
    a = _addon(cat, kind, aid)
    s = a.settings if a else {}
    try:
        ver = str(int(float(s.get("version", "1"))))
    except ValueError:
        ver = "1"
    el = ET.Element(item, {"author": s.get("author", "Scirra"), "id": aid, "version": ver})
    el.text = s.get("name", aid)
    for i, c in enumerate(lst):                 # Construct 2 keeps them sorted by id
        if c.get("id", "") > aid:
            lst.insert(i, el)
            break
    else:
        lst.append(el)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def prune_used(c2: C2Project) -> None:
    plugins = {plugin_of(t.el) for t in c2.object_types()}
    behs = {b.get("id") for t in list(c2.object_types()) + list(c2.families())
            for b in t.el.iter("behavior")}
    for tag, keep in (("used-plugins", plugins), ("used-behaviors", behs)):
        lst = c2.root.find(tag)
        if lst is None:
            continue
        for c in list(lst):
            if c.get("id") not in keep:
                lst.remove(c)


def plugin_flags(cat: Catalog | None, pid: str) -> int:
    a = _addon(cat, "plugin", pid)
    return (flags_value(a.settings.get("flags")) or 0) if a else 0


def is_singleglobal(cat: Catalog | None, pid: str) -> bool:
    return bool(plugin_flags(cat, pid) & 1)


def is_world(cat: Catalog | None, pid: str) -> bool:
    a = _addon(cat, "plugin", pid)
    if a is None:
        return pid in ("Sprite", "Text", "TiledBg", "NinePatch", "Particles", "Shadowlight", "Tilemap")
    return a.settings.get("type", "object").strip().lower() == "world"


def uses_texture(cat: Catalog | None, pid: str) -> bool:
    return bool(plugin_flags(cat, pid) & 2) or pid in ("TiledBg", "NinePatch", "Particles")


def uses_animations(cat: Catalog | None, pid: str) -> bool:
    return bool(plugin_flags(cat, pid) & 128) or pid == "Sprite"


def default_image(cat: Catalog | None, pid: str) -> bytes:
    a = _addon(cat, "plugin", pid)
    if a is not None and a.settings.get("defaultimage"):
        f = Path(a.settings["_dir"]) / a.settings["defaultimage"]
        if f.is_file():
            return f.read_bytes()
    return placeholder_png()


# ---- references inside events -------------------------------------------------------------------

def ace_param_kinds(c2: C2Project, cat: Catalog | None, el: ET.Element) -> list[str] | None:
    """Parameter kinds of a condition/action element, or None when unknown (or when the definition
    found for its id has a different name than the one saved in the file)."""
    d = _ace_def(c2, cat, el)
    if d is None:
        return None
    saved = (el.get("name") or "").strip().lower()
    defname = getattr(d, "name", None) or getattr(d, "list_name", "")
    if saved and defname.strip().lower() != saved:
        return None
    return [p.kind for p in d.params]


def _ace_def(c2: C2Project, cat: Catalog | None, el: ET.Element):
    kind = "condition" if el.tag == "condition" else "action"
    typ, beh = el.get("type", ""), el.get("behavior")
    try:
        iid = int(el.get("id", "0"))
    except ValueError:
        return None
    if typ == "System":
        return B.get("System", kind, iid)
    t = type_el(c2, typ)
    if t is None:
        return None
    if beh:
        bid = None
        for owner in [t] + ([] if is_family(t) else families_of(c2, typ)):
            for bt in owner.iter("behavior-type"):
                if bt.get("name") == beh:
                    b = bt.find("behavior")
                    bid = b.get("id") if b is not None else None
        a = _addon(cat, "behavior", bid) if bid else None
        return (a.conditions if kind == "condition" else a.actions).get(iid) if a else None
    if iid < 0:
        return B.get("common", kind, iid)
    a = _addon(cat, "plugin", plugin_of(t))
    return (a.conditions if kind == "condition" else a.actions).get(iid) if a else None


def _sheets(c2: C2Project):
    for es in c2.event_sheets():
        try:
            yield es, es.el
        except Exception:
            continue


def _aces(root: ET.Element):
    """(parent, element) for every condition and action in a sheet."""
    for parent in root.iter():
        for c in list(parent):
            if c.tag in ("condition", "action"):
                yield parent, c


def _param_values(el: ET.Element, kinds: list[str] | None):
    """(param element, kind or None, is_expression) for each <param> of an ACE."""
    for i, p in enumerate(el.findall("param")):
        k = kinds[i] if kinds is not None and i < len(kinds) else (
            "variadic" if kinds and kinds[-1:] == ["variadic"] else None)
        yield p, k, (k in EXPR_KINDS or k == "variadic" or k is None)


def _splice(text: str, edits: list[tuple[int, int, str]]) -> str:
    for start, end, rep in sorted(edits, reverse=True):
        text = text[:start] + rep + text[end:]
    return text


def _expr_tokens(text: str):
    from ..build.expr import ExprError, tokenize
    try:
        return tokenize(text)
    except ExprError:
        return None


def _object_refs(toks, name_low: str):
    """Positions of `name` used as an object in an expression (Name.X / Name(i).X)."""
    out = []
    for i, t in enumerate(toks):
        if t.kind == "id" and t.text.lower() == name_low:
            prev = toks[i - 1] if i else None
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if (prev is None or prev.text != ".") and nxt is not None and nxt.text in (".", "("):
                out.append(t)
    return out


def _member_refs(toks, owners_low: set[str], self_ok: bool, member_low: str, followed_by_dot: bool | None = None):
    """Positions of `Owner.member` / `Owner(i).member` where Owner is one of `owners_low` (or Self)."""
    out = []
    for i, t in enumerate(toks):
        if t.kind != "id" or t.text.lower() != member_low or i < 2 or toks[i - 1].text != ".":
            continue
        if followed_by_dot is not None:
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if (nxt is not None and nxt.text == ".") != followed_by_dot:
                continue
        j = i - 2
        if toks[j].text == ")":                     # Owner(...).member
            depth = 0
            while j >= 0:
                if toks[j].text == ")":
                    depth += 1
                elif toks[j].text == "(":
                    depth -= 1
                    if depth == 0:
                        break
                j -= 1
            j -= 1
        if j < 0 or toks[j].kind != "id":
            continue
        if j > 0 and toks[j - 1].text == ".":       # A.B.member: B is a behavior, not an object
            continue
        o = toks[j].text.lower()
        if o in owners_low or (o == "self" and self_ok):
            out.append(t)
    return out


def _rewrite_params(c2: C2Project, cat: Catalog | None, fn) -> None:
    """fn(ace_el, param_el, kind, is_expression, text) -> new text or None; applied to every param."""
    for es, root in _sheets(c2):
        changed = False
        for _, el in _aces(root):
            kinds = ace_param_kinds(c2, cat, el)
            for p, k, is_expr in _param_values(el, kinds):
                text = p.text or ""
                if k == "variadic" or (k is None and "{###}" in text):
                    parts = text.split("{###}")
                    new = [fn(el, p, "any", True, part) for part in parts]
                    if any(n is not None and n != o for n, o in zip(new, parts)):
                        p.text = "{###}".join(n if n is not None else o for n, o in zip(new, parts))
                        changed = True
                    continue
                n = fn(el, p, k, is_expr, text)
                if n is not None and n != text:
                    p.text = n
                    changed = True
        if changed:
            es.touch()


def _remove_aces(c2: C2Project, cat: Catalog | None, pred) -> int:
    """Remove every condition/action for which pred(ace_el, kinds) is true; returns how many."""
    n = 0
    for es, root in _sheets(c2):
        hits = [(parent, el) for parent, el in _aces(root) if pred(el, ace_param_kinds(c2, cat, el))]
        for parent, el in hits:
            parent.remove(el)
        if hits:
            es.touch()
            n += len(hits)
    return n


def references(c2: C2Project, cat: Catalog | None, name: str) -> int:
    """How many conditions/actions mention the object/family `name`."""
    low = name.lower()
    count = 0
    for _, root in _sheets(c2):
        for _, el in _aces(root):
            if _ace_mentions_object(c2, cat, el, low, ace_param_kinds(c2, cat, el)):
                count += 1
    return count


def _ace_mentions_object(c2, cat, el, low, kinds) -> bool:
    if el.get("type", "").lower() == low:
        return True
    for p, k, is_expr in _param_values(el, kinds):
        text = (p.text or "").strip()
        if k in ("object", None) and text.lower() == low:
            return True
        if is_expr:
            for part in text.split("{###}"):
                toks = _expr_tokens(part)
                if toks and _object_refs(toks, low):
                    return True
    return False


# ---- instances everywhere ---------------------------------------------------------------------------

def _all_instances(c2: C2Project):
    """(container element, instance element, rel) across all layouts plus global instances."""
    for lay in c2.layouts():
        try:
            root = lay.el
        except Exception:
            continue
        for parent in root.iter():
            for c in list(parent):
                if c.tag == "instance":
                    yield parent, c, lay.rel
    gi = c2.root.find("global-instances")
    if gi is not None:
        for c in list(gi):
            if c.tag == "global-instance":
                yield gi, c, c2.proj.caproj_name


def _instances_of(c2: C2Project, names_low: set[str]):
    for parent, inst, rel in _all_instances(c2):
        if inst.get("type", "").lower() in names_low:
            yield parent, inst, rel


# ---- object types -----------------------------------------------------------------------------------

def object_folder(c2: C2Project, path: tuple[str, ...] = ()) -> ET.Element:
    return _folder(c2, "object-folder", path)


def insert_object(c2: C2Project, cat: Catalog | None, plugin_id: str, name: str | None = None,
                  folder: tuple[str, ...] = (), image: bytes | None = None) -> str:
    """New object type (like Construct 2's Insert New Object). Returns its name."""
    a = _addon(cat, "plugin", plugin_id)
    base = name or (re.sub(r"[^A-Za-z0-9_]", "", (a.settings.get("name", plugin_id) if a else plugin_id)) or "Object")
    if name:
        check_name(name, "object name")
        if name.lower() in (n.lower() for n in type_names(c2)):
            raise EditError(f"There is already an object or family called '{name}'.")
    else:
        base = unique_name(type_names(c2), base)
    name = name or base
    if is_singleglobal(cat, plugin_id):
        if any(plugin_of(t.el) == plugin_id for t in c2.object_types()):
            raise EditError(f"The project already has a {a.settings.get('name', plugin_id) if a else plugin_id} "
                            "object; only one can be added.")
    used = proj_sids(c2.proj)
    el = ET.Element("object-type", {"name": name, "sid": _sid(c2, used)})
    ET.SubElement(el, "plugin", {"id": plugin_id})
    if uses_animations(cat, plugin_id):
        af = ET.SubElement(el, "animation-folder")
        an = ET.SubElement(af, "animation", {"framecount": "1", "loop": "0", "name": "Default", "pingpong": "0",
                                             "repeatcount": "1", "repeatto": "0", "sid": _sid(c2, used),
                                             "speed": "5"})
        ET.SubElement(an, "frame", {"duration": "1", "hotspotX": "0.5", "hotspotY": "0.5"})
        c2.proj.set_file(f"Animations/{name}/Default/000.png", image or default_image(cat, plugin_id))
    elif uses_texture(cat, plugin_id):
        ET.SubElement(el, "texture")
        c2.proj.set_file(f"Textures/{name}.png", image or default_image(cat, plugin_id))
    object_folder(c2, folder).append(el)
    _used(c2, cat, "plugin", plugin_id)
    if is_singleglobal(cat, plugin_id):
        gi = _child(c2.root, "global-instances", CAPROJ_ORDER)
        g = ET.SubElement(gi, "global-instance", {"type": name, "uid": str(c2.next_uid())})
        props = properties_el(cat, "plugin", plugin_id)
        if len(props):
            g.append(props)
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def new_instance(c2: C2Project, cat: Catalog | None, type_name: str, x: float, y: float,
                 uid: int | None = None) -> ET.Element:
    """A layout <instance> of `type_name` with default properties, variables and behaviors."""
    t = type_el(c2, type_name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{type_name}'.")
    pid = plugin_of(t)
    # copy the latest values of an existing instance where possible (like Construct 2 does)
    tmpl = None
    for _, inst, _ in _instances_of(c2, {type_name.lower()}):
        if inst.tag == "instance" and inst.find("world") is not None:
            tmpl = inst
    if tmpl is not None:
        el = copy.deepcopy(tmpl)
        el.set("uid", str(uid if uid is not None else c2.next_uid()))
        w = el.find("world")
        set_child_text(w, "x", fmt_num(round(x)))
        set_child_text(w, "y", fmt_num(round(y)))
        return el
    el = ET.Element("instance", {"type": t.get("name", type_name), "uid": str(uid if uid is not None else c2.next_uid())})
    el.append(properties_el(cat, "plugin", pid))
    iv = _instance_var_values(c2, t)
    if len(iv):
        el.append(iv)
    bi = ET.Element("behavior-instances")
    for owner in families_of(c2, type_name) + [t]:
        for bt in owner.iter("behavior-type"):
            b = bt.find("behavior")
            be = ET.SubElement(bi, "behavior-instance", {"type": bt.get("name", "")})
            be.append(properties_el(cat, "behavior", b.get("id", "") if b is not None else ""))
    if len(bi):
        el.append(bi)
    if not is_world(cat, pid):
        return el
    ets = [e for o in families_of(c2, type_name) + [t] if o.find("effects") is not None
           for e in o.find("effects") if e.tag == "effect-type"]
    if ets:
        ei = ET.SubElement(el, "effect-instances")
        for e in ets:
            x = e.find("effect")
            _write_params(ET.SubElement(ei, "effect-instance", {"type": e.get("name", "")}),
                          _effect_def(cat, x.get("id", "") if x is not None else ""))
    if plugin_flags(cat, pid) & 1024 or pid in ("Sprite", "Text", "TiledBg"):
        ET.SubElement(el, "blend-mode").text = "0"
        ET.SubElement(el, "effect-fallback").text = "0"
    w = ET.SubElement(el, "world")
    width, height, hx, hy = 200, 30, None, None
    if uses_animations(cat, pid):
        fr = t.find(".//frame")
        an = t.find(".//animation")
        data = c2.proj.files.get(f"Animations/{t.get('name')}/{an.get('name') if an is not None else 'Default'}/000.png")
        width, height = png_size(data) if data else (64, 64)
        hx = float(fr.get("hotspotX", "0.5")) if fr is not None else 0.5
        hy = float(fr.get("hotspotY", "0.5")) if fr is not None else 0.5
    elif uses_texture(cat, pid):
        data = c2.proj.files.get(f"Textures/{t.get('name')}.png")
        width, height = png_size(data) if data else (64, 64)
        hx = hy = 0.0
    elif pid not in ("Text",):
        width, height = (72, 30) if not is_world(cat, pid) else (100, 100)
    vals = [("x", round(x)), ("y", round(y)), ("z", 0), ("width", width or 64), ("height", height or 64), ("depth", 0)]
    if hx is not None:
        vals += [("hotspotX", hx), ("hotspotY", hy)]
    vals += [("angle", 0), ("opacity", 1)]
    for k, v in vals:
        ET.SubElement(w, k).text = fmt_num(float(v))
    return el


def _var_default(vtype: str) -> str:
    return {"number": "0", "boolean": "false"}.get(vtype, "")


def _initials(c2: C2Project) -> dict:
    """Initial values typed in the variables dialog, for instances placed later. Construct 2's files
    don't store them (new instances copy an existing one), so they only live for the session."""
    if not hasattr(c2.proj, "var_initials"):
        c2.proj.var_initials = {}
    return c2.proj.var_initials


def _instance_var_values(c2: C2Project, t: ET.Element) -> ET.Element:
    iv = ET.Element("instance-variables")
    owners = ([] if is_family(t) else families_of(c2, t.get("name", ""))) + [t]
    hints = _initials(c2)
    for o in owners:
        ive = o.find("instance-variables")
        for v in (ive if ive is not None else []):
            n, vt = v.get("name", ""), v.get("type", "number")
            val = hints.get((o.get("name", "").lower(), n.lower()))
            try:
                val = _norm_value(vt, val) if val is not None else _var_default(vt)
            except EditError:
                val = _var_default(vt)
            ET.SubElement(iv, n).text = val
    return iv


def place_instance(c2: C2Project, cat: Catalog | None, layout_name: str, layer_name: str | None,
                   type_name: str, x: float, y: float) -> int:
    lay = c2.layout(layout_name)
    if lay is None:
        raise EditError(f"No layout called '{layout_name}'.")
    layers = lay.layers()
    if not layers:
        raise EditError(f"Layout '{layout_name}' has no layers.")
    layer = next((l for l in layers if l.name == layer_name), layers[-1])
    insts = new_instances(c2, cat, type_name, x, y)
    for extra in insts[1:]:
        if extra.find("world") is None:
            _nonworld(lay).append(extra)
        else:
            layer.add_instance_element(extra)
    inst = insts[0]
    if inst.find("world") is None:              # non-world objects (Array, Dictionary, ...)
        nw = lay.el.find("nonworld-instances")
        if nw is None:
            nw = ET.Element("nonworld-instances")
            eff = lay.el.find("effects")
            lay.el.insert(list(lay.el).index(eff) if eff is not None else len(lay.el), nw)
        nw.append(inst)
        lay.touch()
    else:
        layer.add_instance_element(inst)
    return int(inst.get("uid"))


def _nonworld(lay) -> ET.Element:
    nw = lay.el.find("nonworld-instances")
    if nw is None:
        nw = ET.Element("nonworld-instances")
        eff = lay.el.find("effects")
        lay.el.insert(list(lay.el).index(eff) if eff is not None else len(lay.el), nw)
    lay.touch()
    return nw


def rename_object(c2: C2Project, cat: Catalog | None, old: str, new: str) -> None:
    """Rename an object type or family everywhere (instances, families, events, expressions, files)."""
    t = type_el(c2, old)
    if t is None:
        raise EditError(f"No object or family called '{old}'.")
    old = t.get("name", old)
    new = check_name(new, "name")
    if new == old:
        return
    if new.lower() != old.lower() and new.lower() in (n.lower() for n in type_names(c2)):
        raise EditError(f"There is already an object or family called '{new}'.")
    low = old.lower()
    t.set("name", new)
    for _, inst, rel in _instances_of(c2, {low}):
        inst.set("type", new)
        c2.proj.mark_dirty(rel)
    for f in c2.families():
        m = f.el.find("members")
        for c in (m if m is not None else []):
            if (c.text or "").lower() == low:
                c.text = new
    for c in c2.root.iter("container"):
        for ty in c:
            if (ty.text or "").lower() == low:
                ty.text = new
    for es, root in _sheets(c2):
        hit = False
        for _, el in _aces(root):
            if el.get("type", "").lower() == low:
                el.set("type", new)
                hit = True
        if hit:
            es.touch()

    def fix(el, p, k, is_expr, text):
        if k in ("object", None) and text.strip().lower() == low:
            return new
        if is_expr:
            toks = _expr_tokens(text)
            if toks:
                return _splice(text, [(tk.pos, tk.pos + len(tk.text), new) for tk in _object_refs(toks, low)])
        return None
    _rewrite_params(c2, cat, fix)
    # image files follow the name
    for rel in sorted(c2.proj.files):
        if rel.lower().startswith(f"animations/{low}/"):
            c2.proj.rename_file(rel, f"Animations/{new}/" + rel.split("/", 2)[2])
        elif rel.lower() == f"textures/{low}.png":
            c2.proj.rename_file(rel, f"Textures/{new}.png")
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_object(c2: C2Project, cat: Catalog | None, name: str) -> None:
    """Delete an object type or family with its instances and the events that use it."""
    t = type_el(c2, name)
    if t is None:
        raise EditError(f"No object or family called '{name}'.")
    name = t.get("name", name)
    low = name.lower()
    fam = is_family(t)
    if fam:
        _strip_family_data(c2, t, members_of(t))
    _remove_aces(c2, cat, lambda el, kinds: _ace_mentions_object(c2, cat, el, low, kinds))
    if not fam:
        for parent, inst, rel in list(_instances_of(c2, {low})):
            parent.remove(inst)
            c2.proj.mark_dirty(rel)
        for f in list(c2.families()):
            m = f.el.find("members")
            if m is None:
                continue
            for c in list(m):
                if (c.text or "").lower() == low:
                    m.remove(c)
            if not len(m):                      # a family can't be empty
                delete_object(c2, cat, f.name)
        for rel in [r for r in c2.proj.files if r.lower().startswith(f"animations/{low}/")
                    or r.lower() == f"textures/{low}.png"]:
            c2.proj.remove_file(rel)
    if not fam:
        _leave_container(c2, name)
    parent = _parent(c2.root, t)
    if parent is not None:
        parent.remove(t)
    prune_used(c2)
    prune_used_effects(c2)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def clone_object(c2: C2Project, cat: Catalog | None, name: str, new: str | None = None) -> str:
    t = type_el(c2, name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{name}'.")
    name = t.get("name", name)
    new = new or unique_name(type_names(c2), name)
    check_name(new, "object name")
    if new.lower() in (n.lower() for n in type_names(c2)):
        raise EditError(f"There is already an object or family called '{new}'.")
    used = proj_sids(c2.proj)
    el = copy.deepcopy(t)
    el.set("name", new)
    if el.find("container") is not None:          # the copy is not part of the original's container
        el.remove(el.find("container"))
    for e in el.iter():
        if e.get("sid"):
            e.set("sid", _sid(c2, used))
    parent = _parent(c2.root, t)
    parent.insert(list(parent).index(t) + 1, el)
    for rel in [r for r in c2.proj.files if r.lower().startswith(f"animations/{name.lower()}/")]:
        c2.proj.set_file(f"Animations/{new}/" + rel.split("/", 2)[2], c2.proj.files[rel])
    if f"Textures/{name}.png" in c2.proj.files:
        c2.proj.set_file(f"Textures/{new}.png", c2.proj.files[f"Textures/{name}.png"])
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return new


def set_global(c2: C2Project, name: str, on: bool) -> None:
    t = type_el(c2, name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{name}'.")
    if on:
        t.set("global", "1")
    else:
        t.attrib.pop("global", None)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def _parent(root: ET.Element, el: ET.Element) -> ET.Element | None:
    for p in root.iter():
        for c in p:
            if c is el:
                return p
    return None


# ---- families -------------------------------------------------------------------------------------

def new_family(c2: C2Project, cat: Catalog | None, name: str | None, members: list[str]) -> str:
    if not members:
        raise EditError("A family needs at least one object.")
    els = [type_el(c2, m) for m in members]
    if any(e is None or is_family(e) for e in els):
        raise EditError("Only object types can be family members.")
    plugins = {plugin_of(e) for e in els}
    if len(plugins) != 1:
        raise EditError("All the objects in a family must be the same kind of object (the same plugin).")
    name = name or unique_name(type_names(c2), "Family1")
    check_name(name, "family name")
    if name.lower() in (n.lower() for n in type_names(c2)):
        raise EditError(f"There is already an object or family called '{name}'.")
    fams = _child(c2.root, "families", CAPROJ_ORDER)
    f = ET.SubElement(fams, "family", {"name": name, "plugin-id": plugins.pop(), "sid": new_sid(c2.proj)})
    m = ET.SubElement(f, "members")
    for e in els:
        ET.SubElement(m, "member").text = e.get("name")
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def set_family_members(c2: C2Project, cat: Catalog | None, name: str, members: list[str]) -> None:
    f = type_el(c2, name)
    if f is None or not is_family(f):
        raise EditError(f"No family called '{name}'.")
    if not members:
        raise EditError("A family needs at least one object; delete the family instead.")
    pid = f.get("plugin-id", "")
    els = [type_el(c2, m) for m in members]
    if any(e is None or is_family(e) or plugin_of(e) != pid for e in els):
        raise EditError(f"Family members must all be {pid} objects.")
    old = members_of(f)
    old_low = {m.lower() for m in old}
    new_names = [e.get("name") for e in els]
    removed = [m for m in old if m.lower() not in {n.lower() for n in new_names}]
    added = [n for n in new_names if n.lower() not in old_low]
    _strip_family_data(c2, f, removed)
    m = _child(f, "members", FAMILY_ORDER)
    for c in list(m):
        m.remove(c)
    for n in new_names:
        ET.SubElement(m, "member").text = n
    _add_family_data(c2, cat, f, added)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def _strip_family_data(c2: C2Project, f: ET.Element, member_names: list[str]) -> None:
    """Remove the family's variable values and behavior properties from these members' instances."""
    vars_ = {v.get("name") for v in f.iter("instance-variable")}
    behs = {b.get("name") for b in f.iter("behavior-type")}
    for _, inst, rel in _instances_of(c2, {n.lower() for n in member_names}):
        ive = inst.find("instance-variables")
        for c in list(ive if ive is not None else []):
            if c.tag in vars_:
                ive.remove(c)
        if ive is not None and not len(ive):
            inst.remove(ive)
        bi = inst.find("behavior-instances")
        for c in list(bi if bi is not None else []):
            if c.get("type") in behs:
                bi.remove(c)
        if bi is not None and not len(bi):
            inst.remove(bi)
        c2.proj.mark_dirty(rel)


def _add_family_data(c2: C2Project, cat: Catalog | None, f: ET.Element, member_names: list[str]) -> None:
    for v in f.iter("instance-variable"):
        for _, inst, rel in _instances_of(c2, {n.lower() for n in member_names}):
            _set_inst_var(inst, v.get("name"), _var_default(v.get("type", "number")), front=True)
            c2.proj.mark_dirty(rel)
    for bt in f.iter("behavior-type"):
        b = bt.find("behavior")
        for _, inst, rel in _instances_of(c2, {n.lower() for n in member_names}):
            _add_behavior_instance(cat, inst, bt.get("name"), b.get("id") if b is not None else "", front=True)
            c2.proj.mark_dirty(rel)


# ---- instance variables -----------------------------------------------------------------------------

def _var_owner(c2: C2Project, owner: str) -> ET.Element:
    t = type_el(c2, owner)
    if t is None:
        raise EditError(f"No object or family called '{owner}'.")
    return t


def _owner_instances(c2: C2Project, t: ET.Element):
    names = members_of(t) if is_family(t) else [t.get("name")]
    return _instances_of(c2, {n.lower() for n in names})


def _affected(c2: C2Project, t: ET.Element) -> set[str]:
    """Names (lowercase) through which a variable/behavior of `t` can be referred to."""
    names = {t.get("name", "").lower()}
    if is_family(t):
        names |= {m.lower() for m in members_of(t)}
    return names


def _all_var_names(c2: C2Project, t: ET.Element) -> set[str]:
    out = set()
    owners = [t]
    if is_family(t):
        owners += [type_el(c2, m) for m in members_of(t)]
    else:
        owners += families_of(c2, t.get("name", ""))
    for o in owners:
        if o is not None:
            out |= {v.get("name", "").lower() for v in o.iter("instance-variable")}
    return out


def _set_inst_var(inst: ET.Element, name: str, value: str, front: bool = False) -> None:
    ive = inst.find("instance-variables")
    if ive is None:
        ive = ET.Element("instance-variables")
        _insert_ordered(inst, ive, INSTANCE_ORDER)
    cur = ive.find(name)
    if cur is None:
        cur = ET.Element(name)
        if front:
            ive.insert(0, cur)
        else:
            ive.append(cur)
    cur.text = value


def add_instance_variable(c2: C2Project, owner: str, name: str, vtype: str = "number", initial: str | None = None,
                          comment: str = "") -> None:
    t = _var_owner(c2, owner)
    name = check_name(name, "variable name")
    if vtype not in ("number", "string", "boolean"):
        raise EditError("The type must be number, string or boolean.")
    if name.lower() in _all_var_names(c2, t):
        raise EditError(f"'{owner}' already has an instance variable called '{name}'.")
    initial = _norm_value(vtype, initial)
    _initials(c2)[(t.get("name", "").lower(), name.lower())] = initial
    ive = _child(t, "instance-variables", FAMILY_ORDER if is_family(t) else TYPE_ORDER)
    attrs = {"name": name, "sid": new_sid(c2.proj), "type": vtype}
    if comment:
        attrs = {"comment": comment, **attrs}
    ET.SubElement(ive, "instance-variable", attrs)
    for _, inst, rel in _owner_instances(c2, t):
        _set_inst_var(inst, name, initial, front=is_family(t))
        c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def _norm_value(vtype: str, value: str | None) -> str:
    if value is None or value == "":
        return _var_default(vtype)
    if vtype == "number":
        try:
            return fmt_num(float(value))
        except ValueError:
            raise EditError(f"'{value}' is not a number.") from None
    if vtype == "boolean":
        return "true" if str(value).strip().lower() in ("true", "1", "yes") else "false"
    return value


def edit_instance_variable(c2: C2Project, cat: Catalog | None, owner: str, name: str, new_name: str | None = None,
                           vtype: str | None = None, initial: str | None = None, comment: str | None = None,
                           apply_initial: bool = False) -> None:
    t = _var_owner(c2, owner)
    v = next((x for x in t.iter("instance-variable") if x.get("name", "").lower() == name.lower()), None)
    if v is None:
        raise EditError(f"'{owner}' has no instance variable called '{name}'.")
    name = v.get("name")
    if comment is not None:
        if comment:
            v.set("comment", comment)
        else:
            v.attrib.pop("comment", None)
    if vtype and vtype != v.get("type"):
        if vtype not in ("number", "string", "boolean"):
            raise EditError("The type must be number, string or boolean.")
        v.set("type", vtype)
        for _, inst, rel in _owner_instances(c2, t):
            ive = inst.find("instance-variables")
            cur = ive.find(name) if ive is not None else None
            try:
                val = _norm_value(vtype, cur.text if cur is not None else None)
            except EditError:
                val = _var_default(vtype)
            _set_inst_var(inst, name, val)
            c2.proj.mark_dirty(rel)
    if apply_initial and initial is not None:
        val = _norm_value(v.get("type", "number"), initial)
        _initials(c2)[(t.get("name", "").lower(), name.lower())] = val
        for _, inst, rel in _owner_instances(c2, t):
            _set_inst_var(inst, name, val)
            c2.proj.mark_dirty(rel)
    if new_name and new_name != name:
        new_name = check_name(new_name, "variable name")
        if new_name.lower() != name.lower() and new_name.lower() in _all_var_names(c2, t):
            raise EditError(f"'{owner}' already has an instance variable called '{new_name}'.")
        _rename_member(c2, cat, t, name, new_name, "var")
        v.set("name", new_name)
        hints = _initials(c2)
        key = (t.get("name", "").lower(), name.lower())
        if key in hints:
            hints[(key[0], new_name.lower())] = hints.pop(key)
        for _, inst, rel in _owner_instances(c2, t):
            ive = inst.find("instance-variables")
            cur = ive.find(name) if ive is not None else None
            if cur is not None:
                cur.tag = new_name
                c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_instance_variable(c2: C2Project, cat: Catalog | None, owner: str, name: str) -> None:
    t = _var_owner(c2, owner)
    ive = t.find("instance-variables")
    v = next((x for x in (ive if ive is not None else []) if x.get("name", "").lower() == name.lower()), None)
    if v is None:
        raise EditError(f"'{owner}' has no instance variable called '{name}'.")
    name = v.get("name")
    _remove_aces(c2, cat, lambda el, kinds: _ace_mentions_member(c2, cat, el, kinds, t, name, "var"))
    ive.remove(v)
    if not len(ive):
        t.remove(ive)
    for _, inst, rel in _owner_instances(c2, t):
        e = inst.find("instance-variables")
        c = e.find(name) if e is not None else None
        if c is not None:
            e.remove(c)
            if not len(e):
                inst.remove(e)
            c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def move_instance_variable(c2: C2Project, owner: str, name: str, delta: int) -> None:
    t = _var_owner(c2, owner)
    ive = t.find("instance-variables")
    items = list(ive) if ive is not None else []
    i = next((k for k, x in enumerate(items) if x.get("name", "").lower() == name.lower()), None)
    if i is None:
        raise EditError(f"'{owner}' has no instance variable called '{name}'.")
    j = max(0, min(len(items) - 1, i + delta))
    if i != j:
        el = items[i]
        ive.remove(el)
        ive.insert(j, el)
        c2.proj.mark_dirty(c2.proj.caproj_name)


def _ace_mentions_member(c2, cat, el, kinds, t, member: str, what: str) -> bool:
    aff = _affected(c2, t)
    mlow = member.lower()
    on_owner = el.get("type", "").lower() in aff
    if what == "beh" and on_owner and (el.get("behavior") or "").lower() == mlow:
        return True
    for p, k, is_expr in _param_values(el, kinds):
        text = (p.text or "").strip()
        if what == "var" and on_owner and k in ("instvar", "instancevar") and text.lower() == mlow:
            return True
        if is_expr:
            for part in text.split("{###}"):
                toks = _expr_tokens(part)
                if toks and _member_refs(toks, aff, on_owner, mlow, followed_by_dot=(what == "beh")):
                    return True
    return False


def _rename_member(c2: C2Project, cat: Catalog | None, t: ET.Element, old: str, new: str, what: str) -> None:
    """Rename an instance variable ("var") or behavior ("beh") of `t` in all events."""
    aff = _affected(c2, t)
    olow = old.lower()
    if what == "beh":
        for es, root in _sheets(c2):
            hit = False
            for _, el in _aces(root):
                if el.get("type", "").lower() in aff and (el.get("behavior") or "").lower() == olow:
                    el.set("behavior", new)
                    hit = True
            if hit:
                es.touch()

    def fix(el, p, k, is_expr, text):
        on_owner = el.get("type", "").lower() in aff
        if what == "var" and on_owner and k in ("instvar", "instancevar") and text.strip().lower() == olow:
            return new
        if is_expr:
            toks = _expr_tokens(text)
            if toks:
                refs = _member_refs(toks, aff, on_owner, olow, followed_by_dot=(what == "beh"))
                return _splice(text, [(tk.pos, tk.pos + len(tk.text), new) for tk in refs])
        return None
    _rewrite_params(c2, cat, fix)


# ---- behaviors ----------------------------------------------------------------------------------------

def _add_behavior_instance(cat: Catalog | None, inst: ET.Element, bname: str, bid: str, front: bool = False) -> None:
    if inst.tag != "instance":
        return
    bi = inst.find("behavior-instances")
    if bi is None:
        bi = ET.Element("behavior-instances")
        _insert_ordered(inst, bi, INSTANCE_ORDER)
    if any(c.get("type") == bname for c in bi):
        return
    be = ET.Element("behavior-instance", {"type": bname})
    be.append(properties_el(cat, "behavior", bid))
    if front:
        bi.insert(0, be)
    else:
        bi.append(be)


def _all_behavior_names(c2: C2Project, t: ET.Element) -> set[str]:
    owners = [t] + ([type_el(c2, m) for m in members_of(t)] if is_family(t) else families_of(c2, t.get("name", "")))
    return {b.get("name", "").lower() for o in owners if o is not None for b in o.iter("behavior-type")}


def add_behavior(c2: C2Project, cat: Catalog | None, owner: str, behavior_id: str, name: str | None = None) -> str:
    t = _var_owner(c2, owner)
    a = _addon(cat, "behavior", behavior_id)
    base = name or re.sub(r"[^A-Za-z0-9_]", "", (a.settings.get("name", behavior_id) if a else behavior_id)) or "Behavior"
    existing = _all_behavior_names(c2, t)
    if name:
        check_name(name, "behavior name")
        if name.lower() in existing:
            raise EditError(f"'{owner}' already has a behavior called '{name}'.")
    else:
        name = unique_name(existing, base)
    bs = _child(t, "behaviors", FAMILY_ORDER if is_family(t) else TYPE_ORDER)
    bt = ET.SubElement(bs, "behavior-type", {"name": name, "sid": new_sid(c2.proj)})
    ET.SubElement(bt, "behavior", {"id": behavior_id})
    for _, inst, rel in _owner_instances(c2, t):
        _add_behavior_instance(cat, inst, name, behavior_id, front=is_family(t))
        c2.proj.mark_dirty(rel)
    _used(c2, cat, "behavior", behavior_id)
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def rename_behavior(c2: C2Project, cat: Catalog | None, owner: str, old: str, new: str) -> None:
    t = _var_owner(c2, owner)
    bt = next((b for b in t.iter("behavior-type") if b.get("name", "").lower() == old.lower()), None)
    if bt is None:
        raise EditError(f"'{owner}' has no behavior called '{old}'.")
    old = bt.get("name")
    new = check_name(new, "behavior name")
    if new == old:
        return
    if new.lower() != old.lower() and new.lower() in _all_behavior_names(c2, t):
        raise EditError(f"'{owner}' already has a behavior called '{new}'.")
    _rename_member(c2, cat, t, old, new, "beh")
    bt.set("name", new)
    for _, inst, rel in _owner_instances(c2, t):
        for be in inst.iter("behavior-instance"):
            if be.get("type") == old:
                be.set("type", new)
                c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_behavior(c2: C2Project, cat: Catalog | None, owner: str, name: str) -> None:
    t = _var_owner(c2, owner)
    bs = t.find("behaviors")
    bt = next((b for b in (bs if bs is not None else []) if b.get("name", "").lower() == name.lower()), None)
    if bt is None:
        raise EditError(f"'{owner}' has no behavior called '{name}'.")
    name = bt.get("name")
    _remove_aces(c2, cat, lambda el, kinds: _ace_mentions_member(c2, cat, el, kinds, t, name, "beh"))
    bs.remove(bt)
    if not len(bs):
        t.remove(bs)
    for _, inst, rel in _owner_instances(c2, t):
        bi = inst.find("behavior-instances")
        for be in list(bi if bi is not None else []):
            if be.get("type") == name:
                bi.remove(be)
                c2.proj.mark_dirty(rel)
        if bi is not None and not len(bi):
            inst.remove(bi)
    prune_used(c2)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def move_behavior(c2: C2Project, owner: str, name: str, delta: int) -> None:
    t = _var_owner(c2, owner)
    bs = t.find("behaviors")
    items = list(bs) if bs is not None else []
    i = next((k for k, x in enumerate(items) if x.get("name", "").lower() == name.lower()), None)
    if i is None:
        raise EditError(f"'{owner}' has no behavior called '{name}'.")
    j = max(0, min(len(items) - 1, i + delta))
    if i != j:
        el = items[i]
        bs.remove(el)
        bs.insert(j, el)
        c2.proj.mark_dirty(c2.proj.caproj_name)


# ---- effects (WebGL shaders) -----------------------------------------------------------------------
#
# An effect owner is an object type or family (its name), a layer (("layer", layout, layer)) or a
# layout (("layout", layout)).  Object effects:  <effects><effect-type name><effect id/></effect-type>
# on the type, and <effect-instances><effect-instance type=name><parameters><uniform>v</uniform>…
# on each instance.  Layer and layout effects keep their one effect-instance inside the effect-type.
# Parameter values are stored like the runtime uses them (percent as 0-1), sorted by uniform name.

def _effect_def(cat: Catalog | None, effect_id: str):
    return (getattr(cat, "effects", {}) or {}).get(effect_id) if cat is not None else None


def _effect_owner_instances(c2: C2Project, t: ET.Element):
    return [(inst, rel) for _, inst, rel in _owner_instances(c2, t) if inst.tag == "instance"]


def _instance_effects(inst: ET.Element) -> ET.Element:
    ei = inst.find("effect-instances")
    if ei is None:
        ei = ET.Element("effect-instances")
        _insert_ordered(inst, ei, INSTANCE_ORDER)
    for tag, val in (("blend-mode", "0"), ("effect-fallback", "0")):
        if inst.find(tag) is None:
            e = ET.Element(tag)
            e.text = val
            _insert_ordered(inst, e, INSTANCE_ORDER)
    return ei


def owner_label(owner) -> str:
    if isinstance(owner, tuple):
        return f"layer '{owner[2]}'" if owner[0] == "layer" else f"layout '{owner[1]}'"
    return f"'{owner}'"


def _fx_owner(c2: C2Project, owner, create: bool = False):
    """-> (kind, owner element, rel of its file, its <effects> element or None)."""
    if isinstance(owner, tuple):
        lay = c2.layout(owner[1])
        if lay is None:
            raise EditError(f"No layout called '{owner[1]}'.")
        el = lay.el
        if owner[0] == "layer":
            ls = el.find("layers")
            el = next((l for l in (ls if ls is not None else []) if l.get("name") == owner[2]), None)
            if el is None:
                raise EditError(f"No layer called '{owner[2]}'.")
        fx = el.find("effects")
        if fx is None and create:
            fx = ET.SubElement(el, "effects")           # last child, like Construct 2
        return owner[0], el, lay.rel, fx
    t = _var_owner(c2, owner)
    fx = t.find("effects")
    if fx is None and create:
        fx = _child(t, "effects", FAMILY_ORDER if is_family(t) else TYPE_ORDER)
    return "type", t, c2.proj.caproj_name, fx


def effect_names(c2: C2Project, owner) -> list[str]:
    try:
        _, _, _, fx = _fx_owner(c2, owner)
    except EditError:
        return []
    return [e.get("name", "") for e in (fx if fx is not None else []) if e.tag == "effect-type"]


def effect_id(c2: C2Project, owner, name: str) -> str:
    _, _, e = _effect_type_el(c2, owner, name)
    x = e.find("effect")
    return x.get("id", "") if x is not None else ""


def _write_params(ei: ET.Element, d, values: dict[str, float] | None = None) -> None:
    """(Re)write an effect-instance's <parameters>: every parameter, sorted by uniform name."""
    cur = {}
    pe = ei.find("parameters")
    for c in (pe if pe is not None else []):
        try:
            cur[c.tag] = float((c.text or "0").strip())
        except ValueError:
            pass
    if d is not None:
        for p in d.params:
            cur.setdefault(p.uniform, p.initial)
    cur.update(values or {})
    if pe is not None:
        ei.remove(pe)
    if not cur:
        return
    pe = ET.SubElement(ei, "parameters")
    for u in sorted(cur):
        ET.SubElement(pe, u).text = fmt_num(cur[u])


def add_effect(c2: C2Project, cat: Catalog | None, owner, effect_id: str, name: str | None = None) -> str:
    """Add an effect to an object type / family (and all its instances), a layer or a layout."""
    kind, el, rel, _ = _fx_owner(c2, owner)
    d = _effect_def(cat, effect_id)
    if kind == "type" and not is_family(el) and cat is not None and plugin_of(el) \
            and _addon(cat, "plugin", plugin_of(el)) is not None and not plugin_flags(cat, plugin_of(el)) & 1024:
        raise EditError(f"{plugin_of(el)} objects can't have effects.")
    _, _, _, fx = _fx_owner(c2, owner, create=True)
    existing = {e.get("name", "").lower() for e in fx}
    base = re.sub(r"[^A-Za-z0-9_]", "", (d.name if d else effect_id)) or "Effect"
    name = name or unique_name(existing, base)
    check_name(name, "effect name")
    if name.lower() in existing:
        raise EditError(f"{owner_label(owner)} already has an effect called '{name}'.")
    et = ET.SubElement(fx, "effect-type", {"name": name})
    ET.SubElement(et, "effect", {"id": effect_id})
    ue = _child(c2.root, "used-effects", CAPROJ_ORDER)
    if not any(c.get("id") == effect_id for c in ue):
        x = ET.Element("effect", {"author": "Scirra", "id": effect_id})
        x.text = d.name if d else effect_id
        for i, c in enumerate(ue):
            if c.get("id", "") > effect_id:
                ue.insert(i, x)
                break
        else:
            ue.append(x)
    if kind == "type":
        for inst, irel in _effect_owner_instances(c2, el):
            _write_params(ET.SubElement(_instance_effects(inst), "effect-instance", {"type": name}), d)
            c2.proj.mark_dirty(irel)
    else:
        _write_params(ET.SubElement(et, "effect-instance", {"type": name}), d)
    c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def _effect_type_el(c2: C2Project, owner, name: str) -> tuple[ET.Element, ET.Element, ET.Element]:
    _, el, _, fx = _fx_owner(c2, owner)
    e = next((x for x in (fx if fx is not None else []) if x.get("name", "").lower() == name.lower()), None)
    if e is None:
        raise EditError(f"{owner_label(owner)} has no effect called '{name}'.")
    return el, fx, e


def _project_roots(c2: C2Project):
    yield c2.root
    for lay in c2.layouts():
        yield lay.el


def prune_used_effects(c2: C2Project) -> None:
    used = set()
    for root in _project_roots(c2):
        for et in root.iter("effect-type"):
            x = et.find("effect")
            if x is not None and x.get("id"):
                used.add(x.get("id"))
    ue = c2.root.find("used-effects")
    for c in list(ue if ue is not None else []):
        if c.get("id") not in used:
            ue.remove(c)


def delete_effect(c2: C2Project, owner, name: str) -> None:
    kind, _, rel, _ = _fx_owner(c2, owner)
    t, fx, e = _effect_type_el(c2, owner, name)
    name = e.get("name")
    fx.remove(e)
    if kind == "type":
        if not len(fx):
            t.remove(fx)
        for inst, irel in _effect_owner_instances(c2, t):
            ei = inst.find("effect-instances")
            for c in list(ei if ei is not None else []):
                if c.get("type") == name:
                    ei.remove(c)
                    c2.proj.mark_dirty(irel)
            if ei is not None and not len(ei):
                inst.remove(ei)
    c2.proj.mark_dirty(rel)
    prune_used_effects(c2)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def _rename_effect_strings(c2: C2Project, old: str, new: str, types: set[str]) -> None:
    """'Set effect enabled / parameter' style actions name the effect in a string parameter."""
    for es, root in _sheets(c2):
        hit = False
        for _, el in _aces(root):
            if el.get("type", "").lower() in types and not el.get("behavior") \
                    and "effect" in el.get("name", "").lower():
                for p in el.findall("param"):
                    if (p.text or "").strip() == f'"{old}"':
                        p.text = f'"{new}"'
                        hit = True
        if hit:
            es.touch()


def rename_effect(c2: C2Project, owner, old: str, new: str) -> None:
    kind, _, rel, _ = _fx_owner(c2, owner)
    t, fx, e = _effect_type_el(c2, owner, old)
    old = e.get("name")
    new = check_name(new, "effect name")
    if new == old:
        return
    if new.lower() != old.lower() and new.lower() in {x.get("name", "").lower() for x in fx}:
        raise EditError(f"{owner_label(owner)} already has an effect called '{new}'.")
    e.set("name", new)
    if kind == "type":
        for inst, irel in _effect_owner_instances(c2, t):
            for c in inst.iter("effect-instance"):
                if c.get("type") == old:
                    c.set("type", new)
                    c2.proj.mark_dirty(irel)
        _rename_effect_strings(c2, old, new, _affected(c2, t))
    else:
        for c in e.iter("effect-instance"):
            c.set("type", new)
        # System's layer / layout effect actions: only when no other layer or layout uses the old name
        others = sum(1 for lay in c2.layouts() for et in lay.el.iter("effect-type") if et.get("name") == old)
        if not others:
            _rename_effect_strings(c2, old, new, {"system"})
    c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def move_effect(c2: C2Project, owner, name: str, delta: int) -> None:
    kind, _, rel, _ = _fx_owner(c2, owner)
    t, fx, e = _effect_type_el(c2, owner, name)
    items = list(fx)
    i = items.index(e)
    j = max(0, min(len(items) - 1, i + delta))
    if i == j:
        return
    fx.remove(e)
    fx.insert(j, e)
    if kind == "type":
        order = [x.get("name") for x in fx]
        for inst, irel in _effect_owner_instances(c2, t):       # instances keep the same order
            ei = inst.find("effect-instances")
            if ei is not None:
                kids = sorted(list(ei), key=lambda c: order.index(c.get("type")) if c.get("type") in order else -1)
                for c in list(ei):
                    ei.remove(c)
                ei.extend(kids)
                c2.proj.mark_dirty(irel)
    c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def _param_target(c2: C2Project, owner, name: str, uid: str | None) -> tuple[ET.Element, str, ET.Element]:
    """-> (the effect-instance holding the parameters, rel of its file, the effect-type)."""
    kind, t, rel, _ = _fx_owner(c2, owner)
    _, _, et = _effect_type_el(c2, owner, name)
    name = et.get("name")
    if kind != "type":
        ei = et.find("effect-instance")
        if ei is None:
            ei = ET.SubElement(et, "effect-instance", {"type": name})
        return ei, rel, et
    if uid is None:
        raise EditError("Pick an instance to change its effect parameters.")
    for inst, irel in _effect_owner_instances(c2, t):
        if inst.get("uid") == str(uid):
            eis = _instance_effects(inst)
            ei = next((c for c in eis if c.get("type") == name), None)
            if ei is None:
                ei = ET.SubElement(eis, "effect-instance", {"type": name})
            return ei, irel, et
    raise EditError(f"No instance with UID {uid}.")


def effect_params(c2: C2Project, cat: Catalog | None, owner, name: str, uid: str | None = None) -> list:
    """[(uniform, display name, type, value, description)] for an effect on an instance / layer / layout.
    Values are as stored (percent as 0-1).  Without the effect's definition, only stored values are known."""
    ei, _, et = _param_target(c2, owner, name, uid) if (uid is not None or isinstance(owner, tuple)) else (None, "", None)
    if et is None:
        _, _, et = _effect_type_el(c2, owner, name)
    x = et.find("effect")
    d = _effect_def(cat, x.get("id", "") if x is not None else "")
    stored = {}
    pe = ei.find("parameters") if ei is not None else None
    for c in (pe if pe is not None else []):
        try:
            stored[c.tag] = float((c.text or "0").strip())
        except ValueError:
            pass
    if d is not None:
        return [(p.uniform, p.name, p.type, stored.get(p.uniform, p.initial), p.desc) for p in d.params]
    return [(u, u, "float", v, "") for u, v in sorted(stored.items())]


def set_effect_param(c2: C2Project, cat: Catalog | None, owner, name: str, uniform: str, value: float,
                     uid: str | None = None) -> None:
    """Set one shader parameter (percent as 0-1) on an instance's, a layer's or a layout's effect."""
    ei, rel, et = _param_target(c2, owner, name, uid)
    x = et.find("effect")
    d = _effect_def(cat, x.get("id", "") if x is not None else "")
    if d is not None and uniform not in {p.uniform for p in d.params}:
        raise EditError(f"The effect has no parameter '{uniform}'.")
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise EditError("Effect parameters are numbers.") from None
    _write_params(ei, d, {uniform: value})
    c2.proj.mark_dirty(rel)


# ---- containers -----------------------------------------------------------------------------------------

def container_of(c2: C2Project, name: str) -> list[str]:
    """The object types in the same container as `name` (including it), or []."""
    t = type_el(c2, name)
    c = t.find("container") if t is not None and not is_family(t) else None
    return [x.text or "" for x in c] if c is not None else []


def set_container(c2: C2Project, name: str, members: list[str]) -> None:
    """Make `members` (which should include `name`) one container. Fewer than two removes it.
    An object can only be in one container, so members leave their old ones."""
    t = type_el(c2, name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{name}'.")
    els = []
    for m in [name] + [m for m in members if m.lower() != name.lower()]:
        e = type_el(c2, m)
        if e is None or is_family(e):
            raise EditError(f"'{m}' is not an object type (families can't be in containers).")
        if e not in els:
            els.append(e)
    names = [e.get("name") for e in els]
    old = set(n.lower() for n in container_of(c2, name))
    # everyone involved leaves their current container first
    for e in els + [type_el(c2, n) for n in old if type_el(c2, n) is not None]:
        _leave_container(c2, e.get("name"))
    if len(els) >= 2:
        for e in els:
            c = ET.Element("container")
            for n in names:
                ET.SubElement(c, "type").text = n
            _insert_ordered(e, c, TYPE_ORDER)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def _leave_container(c2: C2Project, name: str) -> None:
    rest = [n for n in container_of(c2, name) if n.lower() != name.lower()]
    t = type_el(c2, name)
    c = t.find("container") if t is not None else None
    if c is not None:
        t.remove(c)
    for n in rest:
        o = type_el(c2, n)
        oc = o.find("container") if o is not None else None
        if oc is None:
            continue
        for x in list(oc):
            if (x.text or "").lower() == name.lower():
                oc.remove(x)
        if len(oc) < 2:
            o.remove(oc)


def new_instances(c2: C2Project, cat: Catalog | None, type_name: str, x: float, y: float) -> list[ET.Element]:
    """A new instance of `type_name` plus one of each other object in its container (Construct 2
    always creates container members together)."""
    out = [new_instance(c2, cat, type_name, x, y)]
    uid = int(out[0].get("uid"))
    for m in container_of(c2, type_name):
        if m.lower() != type_name.lower():
            uid += 1
            out.append(new_instance(c2, cat, m, x, y, uid=uid))
    return out


# ---- folders (object, layout and event sheet folders) ---------------------------------------------------

FOLDER_TAGS = {"objects": ("object-folder", "object-type"), "layouts": ("layout-folder", "layout"),
               "events": ("event-folder", "event-sheet")}


def _folder(c2: C2Project, tag: str, path: tuple[str, ...], create: bool = True) -> ET.Element:
    f = c2.root.find(tag)
    if f is None:
        if not create:
            raise EditError("No such folder.")
        f = ET.Element(tag)
        _insert_ordered(c2.root, f, CAPROJ_ORDER)
    for name in path:
        sub = next((c for c in f if c.tag == tag and c.get("name") == name), None)
        if sub is None:
            if not create:
                raise EditError(f"No folder called '{name}'.")
            sub = ET.SubElement(f, tag, {"name": name})
        f = sub
    return f


def new_folder(c2: C2Project, kind: str, path: tuple[str, ...], name: str) -> None:
    tag = FOLDER_TAGS[kind][0]
    name = check_file_name(name, "folder")
    parent = _folder(c2, tag, path)
    if any(c.tag == tag and c.get("name") == name for c in parent):
        raise EditError(f"There is already a folder called '{name}'.")
    ET.SubElement(parent, tag, {"name": name})
    c2.proj.mark_dirty(c2.proj.caproj_name)


def rename_folder(c2: C2Project, kind: str, path: tuple[str, ...], new: str) -> None:
    tag = FOLDER_TAGS[kind][0]
    if not path:
        raise EditError("The top folder can't be renamed.")
    new = check_file_name(new, "folder")
    f = _folder(c2, tag, path, create=False)
    parent = _folder(c2, tag, path[:-1], create=False)
    if any(c is not f and c.tag == tag and c.get("name") == new for c in parent):
        raise EditError(f"There is already a folder called '{new}'.")
    f.set("name", new)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_folder(c2: C2Project, kind: str, path: tuple[str, ...]) -> None:
    """Delete a folder; its contents move up to the parent folder (nothing is deleted)."""
    tag = FOLDER_TAGS[kind][0]
    if not path:
        raise EditError("The top folder can't be deleted.")
    f = _folder(c2, tag, path, create=False)
    parent = _folder(c2, tag, path[:-1], create=False)
    i = list(parent).index(f)
    parent.remove(f)
    for k, c in enumerate(list(f)):
        parent.insert(i + k, c)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def move_to_folder(c2: C2Project, kind: str, item: str, path: tuple[str, ...]) -> None:
    """Move an object type (by name), layout or event sheet (by name) into a folder."""
    tag, item_tag = FOLDER_TAGS[kind]
    top = c2.root.find(tag)
    if top is None:
        raise EditError("No such folder.")
    found = None
    for p in top.iter(tag):
        for c in p:
            if c.tag != item_tag:
                continue
            key = c.get("name", "") if item_tag == "object-type" else (c.text or "").rsplit(".xml", 1)[0]
            if key.lower() == item.lower():
                found = (p, c)
    if found is None:
        raise EditError(f"'{item}' was not found.")
    dest = _folder(c2, tag, path)
    found[0].remove(found[1])
    dest.append(found[1])
    c2.proj.mark_dirty(c2.proj.caproj_name)


# ---- layouts and event sheets -------------------------------------------------------------------------------

def _layer_el(c2: C2Project, name: str, used: set[str]) -> ET.Element:
    ly = ET.Element("layer", {"name": name, "sid": _sid(c2, used)})
    for tag, val in (("initially-visible", "1"), ("background-color", "255,255,255"), ("transparent", "0")):
        ET.SubElement(ly, tag).text = val
    px = ET.SubElement(ly, "parallax")
    ET.SubElement(px, "x").text = "1"
    ET.SubElement(px, "y").text = "1"
    for tag, val in (("zoom-rate", "1"), ("opacity", "1"), ("force-own-texture", "0"), ("global", "0"),
                     ("use-render-cells", "0"), ("blend-mode", "0"), ("effect-fallback", "0")):
        ET.SubElement(ly, tag).text = val
    ET.SubElement(ly, "instances")
    ET.SubElement(ly, "effects")
    return ly


def new_layout(c2: C2Project, name: str | None = None, folder: tuple[str, ...] = (), event_sheet: str | None = "",
               new_sheet: bool = True) -> str:
    """New layout (and, by default, a new event sheet for it, like Construct 2 offers)."""
    names = [l.name for l in c2.layouts()]
    name = check_file_name(name, "layout") if name else unique_name(names, "Layout 1")
    if name.lower() in (n.lower() for n in names) or c2.proj.has(f"Layouts/{name}.xml"):
        raise EditError(f"There is already a layout called '{name}'.")
    if new_sheet:
        sheet_names = [e.name for e in c2.event_sheets()]
        event_sheet = name if name.lower() not in (n.lower() for n in sheet_names) else \
            unique_name(sheet_names, "Event sheet 1")
        new_event_sheet(c2, event_sheet, folder=())
    used = proj_sids(c2.proj)
    root = ET.Element("c2layout")
    ET.SubElement(root, "name").text = name
    ET.SubElement(root, "sid").text = _sid(c2, used)
    ET.SubElement(root, "event-sheet").text = event_sheet or ""
    w, h = c2.window_size
    s = ET.SubElement(root, "size")
    ET.SubElement(s, "width").text = str(w)
    ET.SubElement(s, "height").text = str(h)
    m = ET.SubElement(root, "margins")
    ET.SubElement(m, "horizontal").text = "500"
    ET.SubElement(m, "vertical").text = "500"
    ET.SubElement(root, "unbounded-scrolling").text = "0"
    ls = ET.SubElement(root, "layers")
    ls.append(_layer_el(c2, "Layer 0", used))
    ET.SubElement(root, "nonworld-instances")
    ET.SubElement(root, "effects")
    c2.proj.add_doc(f"Layouts/{name}.xml", root)
    ET.SubElement(_folder(c2, "layout-folder", folder), "layout").text = f"{name}.xml"
    fl = c2.root.find("first-layout")
    if fl is not None and not (fl.text or "").strip():
        fl.text = name
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def new_event_sheet(c2: C2Project, name: str | None = None, folder: tuple[str, ...] = ()) -> str:
    names = [e.name for e in c2.event_sheets()]
    name = check_file_name(name, "event sheet") if name else unique_name(names, "Event sheet 1")
    if name.lower() in (n.lower() for n in names) or c2.proj.has(f"Event sheets/{name}.xml"):
        raise EditError(f"There is already an event sheet called '{name}'.")
    root = ET.Element("c2eventsheet")
    root.append(ET.Comment("Created with Linstruct. The name attributes of conditions and actions "
                           "are only there to make the file easier to read."))
    ET.SubElement(root, "name").text = name
    ET.SubElement(root, "events")
    c2.proj.add_doc(f"Event sheets/{name}.xml", root)
    ET.SubElement(_folder(c2, "event-folder", folder), "event-sheet").text = f"{name}.xml"
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def _listing(c2: C2Project, tag: str, item_tag: str, file_name: str):
    top = c2.root.find(tag)
    for p in (top.iter(tag) if top is not None else []):
        for c in p:
            if c.tag == item_tag and (c.text or "").lower() == file_name.lower():
                return p, c
    return None, None


def _move_uistate(c2: C2Project, base: str, old: str, new: str) -> None:
    o, n = f"{base}/{old}.uistate.xml", f"{base}/{new}.uistate.xml"
    if c2.proj.has(o):
        c2.proj.rename_file(o, n)


def rename_layout(c2: C2Project, cat: Catalog | None, old: str, new: str) -> None:
    lay = c2.layout(old)
    if lay is None:
        raise EditError(f"No layout called '{old}'.")
    old = lay.name
    new = check_file_name(new, "layout")
    if new == old:
        return
    if new.lower() != old.lower() and c2.layout(new) is not None:
        raise EditError(f"There is already a layout called '{new}'.")
    old_file = lay.rel.split("/", 1)[1]
    set_child_text(lay.el, "name", new)
    c2.proj.rename_file(lay.rel, f"Layouts/{new}.xml")
    _move_uistate(c2, "Layouts", old_file[:-4], new)
    _, item = _listing(c2, "layout-folder", "layout", old_file)
    if item is not None:
        item.text = f"{new}.xml"
    fl = c2.root.find("first-layout")
    if fl is not None and (fl.text or "") == old:
        fl.text = new

    def fix(el, p, k, is_expr, text):
        if k == "layout" and text.strip() == old:
            return new
        return None
    _rewrite_params(c2, cat, fix)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_layout(c2: C2Project, cat: Catalog | None, name: str) -> None:
    lay = c2.layout(name)
    if lay is None:
        raise EditError(f"No layout called '{name}'.")
    name = lay.name
    if len(c2.layouts()) <= 1:
        raise EditError("A project needs at least one layout.")
    file_name = lay.rel.split("/", 1)[1]
    _remove_aces(c2, cat, lambda el, kinds: kinds is not None and any(
        k == "layout" and (p.text or "").strip() == name for p, k, _ in _param_values(el, kinds)))
    parent, item = _listing(c2, "layout-folder", "layout", file_name)
    if item is not None:
        parent.remove(item)
    c2.proj.remove_file(lay.rel)
    if c2.proj.has(f"Layouts/{file_name[:-4]}.uistate.xml"):
        c2.proj.remove_file(f"Layouts/{file_name[:-4]}.uistate.xml")
    fl = c2.root.find("first-layout")
    if fl is not None and (fl.text or "") == name:
        fl.text = c2.layouts()[0].name if c2.layouts() else ""
    c2.proj.mark_dirty(c2.proj.caproj_name)


def duplicate_layout(c2: C2Project, name: str, new: str | None = None) -> str:
    lay = c2.layout(name)
    if lay is None:
        raise EditError(f"No layout called '{name}'.")
    names = [l.name for l in c2.layouts()]
    new = check_file_name(new, "layout") if new else unique_name(names, lay.name + " 2" if not lay.name[-1:].isdigit()
                                                                 else lay.name)
    if new.lower() in (n.lower() for n in names):
        raise EditError(f"There is already a layout called '{new}'.")
    root = copy.deepcopy(lay.el)
    set_child_text(root, "name", new)
    used = proj_sids(c2.proj)
    if root.find("sid") is not None:
        set_child_text(root, "sid", _sid(c2, used))
    for e in root.iter():
        if e.get("sid"):
            e.set("sid", _sid(c2, used))
    uid = c2.next_uid()
    for inst in root.iter("instance"):
        if inst.get("uid") is not None:
            inst.set("uid", str(uid))
            uid += 1
    c2.proj.add_doc(f"Layouts/{new}.xml", root)
    parent, item = _listing(c2, "layout-folder", "layout", lay.rel.split("/", 1)[1])
    e = ET.Element("layout")
    e.text = f"{new}.xml"
    if parent is not None:
        parent.insert(list(parent).index(item) + 1, e)
    else:
        _folder(c2, "layout-folder", ()).append(e)
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return new


def rename_event_sheet(c2: C2Project, old: str, new: str) -> None:
    es = c2.event_sheet(old)
    if es is None:
        raise EditError(f"No event sheet called '{old}'.")
    old = es.name
    new = check_file_name(new, "event sheet")
    if new == old:
        return
    if new.lower() != old.lower() and c2.event_sheet(new) is not None:
        raise EditError(f"There is already an event sheet called '{new}'.")
    old_file = es.rel.split("/", 1)[1]
    set_child_text(es.el, "name", new)
    c2.proj.rename_file(es.rel, f"Event sheets/{new}.xml")
    _move_uistate(c2, "Event sheets", old_file[:-4], new)
    _, item = _listing(c2, "event-folder", "event-sheet", old_file)
    if item is not None:
        item.text = f"{new}.xml"
    for lay in c2.layouts():
        if lay.event_sheet == old:
            set_child_text(lay.el, "event-sheet", new)
            lay.touch()
    for s, root in _sheets(c2):
        hit = False
        for inc in root.iter("include"):
            if (inc.text or "") == old:
                inc.text = new
                hit = True
        if hit:
            s.touch()
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_event_sheet(c2: C2Project, name: str) -> None:
    es = c2.event_sheet(name)
    if es is None:
        raise EditError(f"No event sheet called '{name}'.")
    name = es.name
    file_name = es.rel.split("/", 1)[1]
    for lay in c2.layouts():
        if lay.event_sheet == name:
            set_child_text(lay.el, "event-sheet", "")
            lay.touch()
    for s, root in _sheets(c2):
        if s.rel == es.rel:
            continue
        hits = [(p, c) for p in root.iter() for c in list(p) if c.tag == "include" and (c.text or "") == name]
        for p, c in hits:
            p.remove(c)
        if hits:
            s.touch()
    parent, item = _listing(c2, "event-folder", "event-sheet", file_name)
    if item is not None:
        parent.remove(item)
    c2.proj.remove_file(es.rel)
    if c2.proj.has(f"Event sheets/{file_name[:-4]}.uistate.xml"):
        c2.proj.remove_file(f"Event sheets/{file_name[:-4]}.uistate.xml")
    c2.proj.mark_dirty(c2.proj.caproj_name)


# ---- layers ---------------------------------------------------------------------------------------------

def _layers_el(c2: C2Project, layout: str) -> tuple:
    lay = c2.layout(layout)
    if lay is None:
        raise EditError(f"No layout called '{layout}'.")
    ls = lay.el.find("layers")
    if ls is None:
        ls = ET.SubElement(lay.el, "layers")
    return lay, ls


def add_layer(c2: C2Project, layout: str, name: str | None = None, index: int | None = None) -> str:
    lay, ls = _layers_el(c2, layout)
    names = [l.get("name", "") for l in ls]
    name = (name or "").strip() or unique_name(names, f"Layer {len(names)}")
    if name.lower() in (n.lower() for n in names):
        raise EditError(f"There is already a layer called '{name}'.")
    ly = _layer_el(c2, name, proj_sids(c2.proj))
    ls.insert(len(ls) if index is None else max(0, min(len(ls), index)), ly)
    lay.touch()
    return name


def rename_layer(c2: C2Project, layout: str, old: str, new: str) -> None:
    lay, ls = _layers_el(c2, layout)
    ly = next((l for l in ls if l.get("name") == old), None)
    if ly is None:
        raise EditError(f"No layer called '{old}'.")
    new = (new or "").strip()
    if not new:
        raise EditError("The layer name can't be empty.")
    if new != old and new.lower() in (l.get("name", "").lower() for l in ls if l is not ly):
        raise EditError(f"There is already a layer called '{new}'.")
    ly.set("name", new)
    lay.touch()


def delete_layer(c2: C2Project, layout: str, name: str) -> None:
    lay, ls = _layers_el(c2, layout)
    ly = next((l for l in ls if l.get("name") == name), None)
    if ly is None:
        raise EditError(f"No layer called '{name}'.")
    if len(ls) <= 1:
        raise EditError("A layout needs at least one layer.")
    ls.remove(ly)
    lay.touch()


def move_layer(c2: C2Project, layout: str, name: str, delta: int) -> None:
    """delta > 0 moves the layer up (drawn later, on top)."""
    lay, ls = _layers_el(c2, layout)
    items = list(ls)
    i = next((k for k, l in enumerate(items) if l.get("name") == name), None)
    if i is None:
        raise EditError(f"No layer called '{name}'.")
    j = max(0, min(len(items) - 1, i + delta))
    if i != j:
        ls.remove(items[i])
        ls.insert(j, items[i])
        lay.touch()


def move_instances_to_layer(c2: C2Project, layout: str, uids: list[int], layer: str) -> None:
    lay, ls = _layers_el(c2, layout)
    dest = next((l for l in ls if l.get("name") == layer), None)
    if dest is None:
        raise EditError(f"No layer called '{layer}'.")
    di = dest.find("instances")
    if di is None:
        di = ET.Element("instances")
        eff = dest.find("effects")
        dest.insert(list(dest).index(eff) if eff is not None else len(dest), di)
    want = {str(u) for u in uids}
    for l in ls:
        ins = l.find("instances")
        for c in list(ins if ins is not None else []):
            if c.get("uid") in want and l is not dest:
                ins.remove(c)
                di.append(c)
    lay.touch()


# ---- sounds, music and files -----------------------------------------------------------------------------

FILE_FOLDERS = {"sounds": ("sounds-folder", "Sounds"), "music": ("music-folder", "Music"),
                "files": ("files-folder", "Files")}


def import_file(c2: C2Project, kind: str, file_name: str, data: bytes, folder: tuple[str, ...] = ()) -> str:
    tag, sub = FILE_FOLDERS[kind]
    file_name = check_file_name(file_name, "file")
    if kind in ("sounds", "music") and not file_name.lower().endswith((".ogg", ".m4a", ".wav", ".mp3", ".webm")):
        raise EditError("Sounds and music must be audio files (.ogg / .m4a recommended).")
    top = _child(c2.root, tag, CAPROJ_ORDER)
    f = top
    for name in folder:
        nxt = next((c for c in f if c.tag == "file-folder" and c.get("name") == name), None)
        if nxt is None:
            nxt = ET.SubElement(f, "file-folder", {"name": name})
        f = nxt
    existing = [c.get("name", "") for c in top.iter("file")]
    if file_name.lower() in (e.lower() for e in existing):
        el = next(c for c in top.iter("file") if c.get("name", "").lower() == file_name.lower())
        file_name = el.get("name")
    else:
        ET.SubElement(f, "file", {"name": file_name})
    c2.proj.set_file(f"{sub}/{file_name}", data)
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return file_name


def project_file_path(c2: C2Project, kind: str, file_name: str) -> str | None:
    _, sub = FILE_FOLDERS[kind]
    low = {r.lower(): r for r in c2.proj.files}
    for d in (sub, "Files", "Sounds", "Music"):
        r = low.get(f"{d}/{file_name}".lower())
        if r:
            return r
    return None


def remove_project_file(c2: C2Project, kind: str, file_name: str) -> None:
    tag, _ = FILE_FOLDERS[kind]
    top = c2.root.find(tag)
    hit = None
    for p in (top.iter() if top is not None else []):
        for c in p:
            if c.tag == "file" and c.get("name", "").lower() == file_name.lower():
                hit = (p, c)
    if hit is None:
        raise EditError(f"'{file_name}' is not in the project.")
    hit[0].remove(hit[1])
    rel = project_file_path(c2, kind, file_name)
    if rel:
        still_listed = any(c.get("name", "").lower() == file_name.lower()
                           for k in FILE_FOLDERS
                           for c in (c2.root.find(FILE_FOLDERS[k][0]).iter("file")
                                     if c2.root.find(FILE_FOLDERS[k][0]) is not None else []))
        if not still_listed:
            c2.proj.remove_file(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


# ---- sprite animations -------------------------------------------------------------------------------------

def _anim_el(c2: C2Project, type_name: str, anim: str) -> tuple[ET.Element, ET.Element]:
    t = type_el(c2, type_name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{type_name}'.")
    a = next((x for x in t.iter("animation") if x.get("name", "").lower() == anim.lower()), None)
    if a is None:
        raise EditError(f"'{type_name}' has no animation called '{anim}'.")
    return t, a


def _frame_rel(type_name: str, anim: str, i: int) -> str:
    return f"Animations/{type_name}/{anim}/{i:03d}.png"


def _frame_files(c2: C2Project, t: ET.Element, a: ET.Element) -> list[bytes | None]:
    n = len(a.findall("frame"))
    return [c2.proj.files.get(_frame_rel(t.get("name"), a.get("name"), i)) for i in range(n)]


def _write_frame_files(c2: C2Project, t: ET.Element, a: ET.Element, data: list[bytes | None], old_count: int) -> None:
    for i in range(max(old_count, len(data))):
        rel = _frame_rel(t.get("name"), a.get("name"), i)
        if i < len(data) and data[i] is not None:
            if c2.proj.files.get(rel) is not data[i]:
                c2.proj.set_file(rel, data[i])
        elif c2.proj.has(rel):
            c2.proj.remove_file(rel)
    a.set("framecount", str(len(a.findall("frame"))))
    c2.proj.mark_dirty(c2.proj.caproj_name)


def add_animation(c2: C2Project, type_name: str, name: str | None = None, image: bytes | None = None) -> str:
    t = type_el(c2, type_name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{type_name}'.")
    af = _child(t, "animation-folder", TYPE_ORDER)
    names = [a.get("name", "") for a in t.iter("animation")]
    name = (name or "").strip() or unique_name(names, "Animation 1")
    check_file_name(name, "animation")
    if name.lower() in (n.lower() for n in names):
        raise EditError(f"There is already an animation called '{name}'.")
    an = ET.SubElement(af, "animation", {"framecount": "1", "loop": "0", "name": name, "pingpong": "0",
                                         "repeatcount": "1", "repeatto": "0", "sid": new_sid(c2.proj), "speed": "5"})
    first = t.find(".//frame")
    hx, hy = (first.get("hotspotX", "0.5"), first.get("hotspotY", "0.5")) if first is not None else ("0.5", "0.5")
    ET.SubElement(an, "frame", {"duration": "1", "hotspotX": hx, "hotspotY": hy})
    if image is None:
        src = next((c2.proj.files.get(_frame_rel(t.get("name"), a.get("name"), 0)) for a in t.iter("animation")
                    if a is not an), None)
        image = src or placeholder_png()
    c2.proj.set_file(_frame_rel(t.get("name"), name, 0), image)
    c2.proj.mark_dirty(c2.proj.caproj_name)
    return name


def rename_animation(c2: C2Project, type_name: str, old: str, new: str) -> None:
    t, a = _anim_el(c2, type_name, old)
    old = a.get("name")
    new = check_file_name(new, "animation")
    if new == old:
        return
    if new.lower() in (x.get("name", "").lower() for x in t.iter("animation") if x is not a):
        raise EditError(f"There is already an animation called '{new}'.")
    data = _frame_files(c2, t, a)
    for i in range(len(data)):
        rel = _frame_rel(t.get("name"), old, i)
        if c2.proj.has(rel):
            c2.proj.rename_file(rel, _frame_rel(t.get("name"), new, i))
    a.set("name", new)
    for _, inst, rel in _instances_of(c2, {t.get("name").lower()}):
        p = inst.find("properties")
        if p is not None and child_text(p, "initial-animation") == old:
            set_child_text(p, "initial-animation", new)
            c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_animation(c2: C2Project, type_name: str, name: str) -> None:
    t, a = _anim_el(c2, type_name, name)
    if len(list(t.iter("animation"))) <= 1:
        raise EditError("A sprite needs at least one animation.")
    data = _frame_files(c2, t, a)
    for i in range(len(data)):
        rel = _frame_rel(t.get("name"), a.get("name"), i)
        if c2.proj.has(rel):
            c2.proj.remove_file(rel)
    _parent(t, a).remove(a)
    first = next(t.iter("animation")).get("name")
    for _, inst, rel in _instances_of(c2, {t.get("name").lower()}):
        p = inst.find("properties")
        if p is not None and child_text(p, "initial-animation") == a.get("name"):
            set_child_text(p, "initial-animation", first)
            c2.proj.mark_dirty(rel)
    c2.proj.mark_dirty(c2.proj.caproj_name)


ANIM_ATTRS = {"speed", "loop", "repeatcount", "repeatto", "pingpong"}


def set_animation_attr(c2: C2Project, type_name: str, anim: str, key: str, value: str) -> None:
    if key not in ANIM_ATTRS:
        raise EditError(f"Unknown animation property '{key}'.")
    _, a = _anim_el(c2, type_name, anim)
    a.set(key, value)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def add_frame(c2: C2Project, type_name: str, anim: str, image: bytes, index: int | None = None,
              copy_from: int | None = None) -> int:
    t, a = _anim_el(c2, type_name, anim)
    frames = a.findall("frame")
    data = _frame_files(c2, t, a)
    i = len(frames) if index is None else max(0, min(len(frames), index))
    src = frames[copy_from] if copy_from is not None and 0 <= copy_from < len(frames) else (frames[-1] if frames else None)
    fr = copy.deepcopy(src) if src is not None else ET.Element("frame", {"duration": "1", "hotspotX": "0.5",
                                                                           "hotspotY": "0.5"})
    fr.attrib.pop("original-source", None)
    fr.tail = None
    kids = list(a)
    a.insert(kids.index(frames[i]) if i < len(frames) else len(kids), fr)
    data.insert(i, image)
    _write_frame_files(c2, t, a, data, len(frames))
    return i


def replace_frame_image(c2: C2Project, type_name: str, anim: str, index: int, image: bytes) -> None:
    t, a = _anim_el(c2, type_name, anim)
    if not 0 <= index < len(a.findall("frame")):
        raise EditError("No such frame.")
    fr = a.findall("frame")[index]
    fr.attrib.pop("original-source", None)
    c2.proj.set_file(_frame_rel(t.get("name"), a.get("name"), index), image)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def delete_frame(c2: C2Project, type_name: str, anim: str, index: int) -> None:
    t, a = _anim_el(c2, type_name, anim)
    frames = a.findall("frame")
    if len(frames) <= 1:
        raise EditError("An animation needs at least one frame.")
    if not 0 <= index < len(frames):
        raise EditError("No such frame.")
    data = _frame_files(c2, t, a)
    a.remove(frames[index])
    del data[index]
    _write_frame_files(c2, t, a, data, len(frames))


def move_frame(c2: C2Project, type_name: str, anim: str, index: int, to: int) -> None:
    t, a = _anim_el(c2, type_name, anim)
    frames = a.findall("frame")
    to = max(0, min(len(frames) - 1, to))
    if index == to or not 0 <= index < len(frames):
        return
    data = _frame_files(c2, t, a)
    kids = list(a)
    fr = frames[index]
    a.remove(fr)
    rest = a.findall("frame")
    a.insert(list(a).index(rest[to]) if to < len(rest) else len(kids) - 1, fr)
    data.insert(to, data.pop(index))
    _write_frame_files(c2, t, a, data, len(frames))


def set_frame(c2: C2Project, type_name: str, anim: str, index: int, hotspot: tuple[float, float] | None = None,
              duration: float | None = None, image_points: list[tuple[str, float, float]] | None = None,
              collision: list[tuple[float, float]] | None | bool = False, all_frames: bool = False) -> None:
    """Hotspot / image points / collision polygon (normalised 0..1) / duration of a frame.
    collision=None removes the custom polygon (bounding box); False leaves it unchanged."""
    _, a = _anim_el(c2, type_name, anim)
    frames = a.findall("frame")
    if not 0 <= index < len(frames):
        raise EditError("No such frame.")
    targets = frames if all_frames else [frames[index]]
    for fr in targets:
        if hotspot is not None:
            fr.set("hotspotX", fmt_num(round(hotspot[0], 6)))
            fr.set("hotspotY", fmt_num(round(hotspot[1], 6)))
        if duration is not None:
            fr.set("duration", fmt_num(duration))
        if image_points is not None:
            for ip in fr.findall("image-point"):
                fr.remove(ip)
            for name, x, y in image_points:
                ET.SubElement(fr, "image-point", {"name": name, "x": fmt_num(round(x, 6)), "y": fmt_num(round(y, 6))})
        if collision is not False:
            for cp in fr.findall("collision-poly"):
                fr.remove(cp)
            if collision:
                cp = ET.Element("collision-poly")
                for x, y in collision:
                    ET.SubElement(cp, "point", {"x": fmt_num(round(x, 6)), "y": fmt_num(round(y, 6))})
                fr.insert(0, cp)
    c2.proj.mark_dirty(c2.proj.caproj_name)


def set_texture(c2: C2Project, type_name: str, image: bytes) -> None:
    t = type_el(c2, type_name)
    if t is None or is_family(t):
        raise EditError(f"No object type called '{type_name}'.")
    tex = t.find("texture")
    if tex is not None:
        tex.attrib.pop("original-source", None)
    c2.proj.set_file(f"Textures/{t.get('name')}.png", image)
    c2.proj.mark_dirty(c2.proj.caproj_name)
