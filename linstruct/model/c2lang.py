"""Texts for the built-in (System and common) conditions/actions, read from the
Construct 2 install's language file (languages/en-US.xml): descriptions,
display sentences, parameter descriptions and combo option names."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=4)
def load(install: str) -> dict:
    """{(owner, kind, id): {"name", "display", "desc", "params": [(name, desc, [options])]}}"""
    f = Path(install) / "languages" / "en-US.xml"
    if not f.is_file():
        return {}
    try:
        src = f.read_text(encoding="utf-8-sig", errors="replace")
        src = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", src)
        root = ET.fromstring(src)
    except (OSError, ET.ParseError):
        return {}

    def grp(el, name):
        return next((g for g in el.findall("group") if g.get("name") == name), None) if el is not None else None
    out = {}
    plugins = grp(root, "plugins")
    for owner, gname in (("System", "system"), ("common", "common")):
        o = grp(plugins, gname)
        for kind, k in (("condition", "cnds"), ("action", "acts")):
            g = grp(o, k)
            if g is None:
                continue
            s = {x.get("id"): " ".join((x.text or "").split()) for x in g.findall("string")}
            for key in s:
                if not re.fullmatch(r"-?\d+", key):
                    continue
                params, n = [], 0
                while f"{key}-p{n}" in s:
                    opts, j = [], 0
                    while f"{key}-p{n}-opt{j}" in s:
                        opts.append(s[f"{key}-p{n}-opt{j}"])
                        j += 1
                    params.append((s[f"{key}-p{n}"], s.get(f"{key}-p{n}-desc", ""), opts))
                    n += 1
                disp = re.sub(r"\[/?[a-z]+\]", "", s.get(f"{key}-display", ""))
                out[(owner, kind, int(key))] = {"name": s[key], "display": disp, "desc": s.get(f"{key}-desc", ""),
                                                "params": params}
    return out


@lru_cache(maxsize=256)
def lookup(install: str, key: str) -> str | None:
    """A language-file string by path, e.g. 'project\\misc\\text-initialtext' (used as default
    property values in plugins' edittime.js). None when not found."""
    f = Path(install) / "languages" / "en-US.xml"
    parts = [p for p in key.replace("/", "\\").split("\\") if p]
    if not f.is_file() or len(parts) < 2:
        return None
    root = _tree(str(f))
    if root is None:
        return None
    node = root
    for g in parts[:-1]:
        node = next((x for x in node.findall("group") if x.get("name") == g), None)
        if node is None:
            return None
    s = next((x for x in node.findall("string") if x.get("id") == parts[-1]), None)
    return " ".join((s.text or "").split()) if s is not None else None


@lru_cache(maxsize=2)
def _tree(path: str):
    try:
        src = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        src = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", src)
        return ET.fromstring(src)
    except (OSError, ET.ParseError):
        return None
