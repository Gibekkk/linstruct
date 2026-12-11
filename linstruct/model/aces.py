"""Conditions/actions/expressions ("ACEs") of plugins and behaviors.

Read from the edittime.js files of an existing Construct 2 install
(<install>/exporters/html5/{plugins,behaviors}/*/edittime.js). Those files are
a sequence of SDK calls, e.g.

    AddComboParamOption("Left");
    AddComboParam("Mouse button", "Mouse button to check.");
    AddCondition(0, cf_trigger, "On click", "Mouse", "On {0} button {1}", "...", "OnClick");

so a small tokenizer over the call arguments is enough; no JS engine needed.
Without an install, events are still shown and editable (raw parameter text),
just less pretty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

CMP = ["=", "≠", "<", "≤", ">", "≥"]


@dataclass
class Param:
    kind: str                 # "number", "string", "any", "combo", "cmp", "object", "layout", ...
    name: str
    desc: str = ""
    default: str = ""
    options: list[str] = field(default_factory=list)


@dataclass
class Ace:
    kind: str                 # "condition", "action", "expression"
    id: int
    flags: str
    list_name: str
    category: str
    display: str
    desc: str
    script: str
    params: list[Param] = field(default_factory=list)


@dataclass
class Addon:
    id: str
    name: str
    kind: str                 # "plugin" | "behavior"
    settings: dict[str, str]
    conditions: dict[int, Ace] = field(default_factory=dict)
    actions: dict[int, Ace] = field(default_factory=dict)
    expressions: dict[int, Ace] = field(default_factory=dict)


_CALL = re.compile(r"\b(Add\w+|ACESDone)\s*\(")


def _args(src: str, i: int) -> tuple[list[str], int]:
    """Parse JS call arguments starting after '('. Returns (args, index after ')')."""
    args, cur, depth = [], [], 0
    while i < len(src):
        c = src[i]
        if c in "\"'":
            q, j, buf = c, i + 1, []
            while j < len(src) and src[j] != q:
                if src[j] == "\\" and j + 1 < len(src):
                    nxt = src[j + 1]
                    buf.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            cur.append("\x00" + "".join(buf) + "\x01")   # \x00..\x01 marks a string literal
            i = j + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                args.append("".join(cur).strip())
                return [a for a in args if a != ""] if args != [""] else [], i + 1
            depth -= 1
        elif c == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        elif c == "/" and src[i:i + 2] == "//":
            i = src.find("\n", i)
            i = len(src) if i < 0 else i
            continue
        cur.append(c)
        i += 1
    return args, i


def _s(a: str) -> str:
    """Value of a string-literal argument (concatenations joined)."""
    parts = re.findall(r"\x00([^\x01]*)\x01", a)
    return "".join(parts) if parts else a.strip()


def _settings(src: str) -> dict[str, str]:
    m = re.search(r"function\s+Get(?:Plugin|Behavior)Settings\s*\(\s*\)\s*\{\s*return\s*\{(.*?)\}\s*;?\s*\}", src, re.S)
    out: dict[str, str] = {}
    if m:
        for k, v in re.findall(r'"([^"]+)"\s*:\s*("(?:[^"\\]|\\.)*"|[^,\n]+)', m.group(1)):
            out[k] = v.strip().strip('"')
    return out


_PARAM_KIND = {
    "AddNumberParam": "number", "AddStringParam": "string", "AddAnyTypeParam": "any",
    "AddCmpParam": "cmp", "AddComboParam": "combo", "AddObjectParam": "object",
    "AddLayerParam": "layer", "AddLayoutParam": "layout", "AddKeybParam": "key",
    "AddAnimationParam": "animation", "AddAudioFileParam": "audio", "AddVariadicParams": "variadic",
    "AddFileParam": "file", "AddInstanceVarParam": "instancevar", "AddEaseParam": "ease",
    "AddFunctionNameParam": "string", "AddObjectInstanceVarParam": "objinstvar",
}

# edittime flag constants (Construct 2 plugin SDK)
PLUGIN_FLAGS = {"pf_singleglobal": 1, "pf_texture": 2, "pf_position_aces": 4, "pf_size_aces": 8,
                "pf_angle_aces": 16, "pf_appearance_aces": 32, "pf_tiling": 64, "pf_animations": 128,
                "pf_zorder_aces": 256, "pf_nosize": 512, "pf_effects": 1024, "pf_predraw": 2048,
                "pf_deprecated": 4096}


def flags_value(raw: str | None) -> int | None:
    """Integer value of an edittime "flags" expression like "pf_a | pf_b" (None if absent)."""
    if raw is None:
        return None
    raw = raw.strip()
    if raw.isdigit():
        return int(raw)
    v = 0
    for name in re.findall(r"[A-Za-z_]\w*", raw):
        v |= PLUGIN_FLAGS.get(name, 0)
    return v


def strip_js_comments(src: str) -> str:
    """Remove // and /* */ comments (the SDK template has example calls in comments)."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def parse_edittime(src: str, kind: str) -> Addon:
    src = strip_js_comments(src)
    st = _settings(src)
    addon = Addon(st.get("id", ""), st.get("name", st.get("id", "")), kind, st)
    params: list[Param] = []
    options: list[str] = []
    for m in _CALL.finditer(src):
        fn = m.group(1)
        if fn == "ACESDone":
            break
        args, _ = _args(src, m.end())
        if fn == "AddComboParamOption" and args:
            options.append(_s(args[0]))
        elif fn in _PARAM_KIND:
            pk = _PARAM_KIND[fn]
            name = _s(args[0]) if args else ""
            desc = _s(args[1]) if len(args) > 1 else ""
            default = _s(args[2]) if len(args) > 2 else ""
            p = Param(pk, name, desc, default)
            if pk == "combo":
                p.options, options = options, []
            params.append(p)
        elif fn in ("AddCondition", "AddAction", "AddExpression") and len(args) >= 5:
            try:
                ace_id = int(args[0].strip())
            except ValueError:
                params = []
                continue
            k = {"AddCondition": "condition", "AddAction": "action", "AddExpression": "expression"}[fn]
            if k == "expression":
                ace = Ace(k, ace_id, args[1].strip(), _s(args[2]), _s(args[3]), _s(args[4]),
                          _s(args[5]) if len(args) > 5 else "", _s(args[4]), params)
            else:
                ace = Ace(k, ace_id, args[1].strip(), _s(args[2]), _s(args[3]), _s(args[4]),
                          _s(args[5]) if len(args) > 5 else "", _s(args[6]) if len(args) > 6 else "", params)
            getattr(addon, k + "s")[ace_id] = ace
            params = []
    return addon


@dataclass
class EffectParam:
    name: str
    uniform: str
    type: str                 # "float" or "percent"
    initial: float
    desc: str = ""


@dataclass
class Effect:
    """A WebGL effect (shader) from the install's effects/<id>.xml + <id>.fx."""
    id: str
    name: str
    category: str
    desc: str
    params: list[EffectParam] = field(default_factory=list)


def parse_effect_xml(src: str) -> Effect | None:
    import xml.etree.ElementTree as ET
    src = re.sub(r"^\ufeff", "", src)
    try:
        root = ET.fromstring(src.encode("utf-8"))
    except ET.ParseError:
        return None
    t = lambda el, tag, d="": " ".join((el.findtext(tag) or d).split())
    eid = t(root, "id")
    if not eid:
        return None
    params = []
    for p in root.iter("param"):
        try:
            init = float(t(p, "initial", "0"))
        except ValueError:
            init = 0.0
        params.append(EffectParam(t(p, "name"), t(p, "uniform"), t(p, "type", "float").lower(), init,
                                  t(p, "description")))
    return Effect(eid, t(root, "name", eid), t(root, "category", "General"), t(root, "description"), params)


class Catalog:
    """All plugins/behaviors (and effects) of a Construct 2 install, by id."""

    def __init__(self) -> None:
        self.plugins: dict[str, Addon] = {}
        self.behaviors: dict[str, Addon] = {}
        self.effects: dict[str, Effect] = {}
        self.root: Path | None = None

    @classmethod
    def load(cls, install: str | Path) -> "Catalog":
        cat = cls()
        root = Path(install)
        base = root / "exporters" / "html5"
        if not base.is_dir():
            return cat
        cat.root = root
        for sub, kind, store in (("plugins", "plugin", cat.plugins), ("behaviors", "behavior", cat.behaviors)):
            for f in sorted((base / sub).glob("*/edittime.js")):
                try:
                    a = parse_edittime(f.read_text(encoding="utf-8", errors="replace"), kind)
                except Exception:
                    continue
                if a.id:
                    a.settings["_dir"] = str(f.parent)
                    store[a.id] = a
        for f in sorted((root / "effects").glob("*.xml")):
            if not f.with_suffix(".fx").is_file():
                continue
            try:
                e = parse_effect_xml(f.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                continue
            if e is not None:
                cat.effects[e.id] = e
        return cat

    def __bool__(self) -> bool:
        return bool(self.plugins)


def _strip_tags(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s)


def param_display(p: Param | None, raw: str) -> str:
    if p is None:
        return raw.replace("{###}", ", ")
    if p.kind == "variadic":
        return raw.replace("{###}", ", ")
    if p.kind in ("combo", "key") and p.options:
        try:
            return p.options[int(raw)]
        except (ValueError, IndexError):
            return raw
    if p.kind == "cmp":
        try:
            return CMP[int(raw)]
        except (ValueError, IndexError):
            return raw
    return raw


def describe(ace: Ace | None, my: str, params: list[str], fallback_name: str) -> str:
    """Human text for a condition/action, like the C2 event sheet shows it."""
    if ace is None or not ace.display:
        if params:
            return f"{fallback_name}: " + ", ".join(params)
        return fallback_name
    out = ace.display
    out = out.replace("{my}", my)
    for i, raw in enumerate(params):
        p = ace.params[i] if i < len(ace.params) else None
        out = out.replace("{" + str(i) + "}", param_display(p, raw))
    out = re.sub(r"\{\.\.\.\}", ", ".join(params[len(ace.params):]).replace("{###}", ", "), out)
    return _strip_tags(out)
