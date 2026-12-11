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
