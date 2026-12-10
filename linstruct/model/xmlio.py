"""Reading and writing Construct 2 XML files.

Construct 2 writes its XML in one fixed style, and we copy it exactly so a file
we save diffs cleanly against one Construct 2 saved (and Construct 2 has no
reason to choke on it):

    <BOM><?xml version="1.0" encoding="utf-8" ?>\r\n
    4-space indentation, CRLF line ends,
    attributes sorted by name,
    empty elements as `<tag />`, elements with text on one line,
    `"`, `'`, `&`, `<`, `>` escaped in text and attributes (comments verbatim),
    line breaks inside text/comments written with the file's own newline
    (the XML parser normalizes them to \n; C2's writer turns them back).

Files we did not modify are never re-serialized: the project keeps their
original bytes (see project.py). This module is only used for files the editor
actually changed.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

BOM = "﻿"
HEADER = '<?xml version="1.0" encoding="utf-8" ?>'


# C2 writes empty value elements as <a></a> and empty containers as <a />.
# The XML parser cannot tell them apart, so mark the first kind before parsing
# (with a private-use character) and keep it as text "" (vs. None for <a />).
_EMPTY_PAIR = re.compile(rb"<([A-Za-z_][\w.\-:]*)((?:\s[^<>]*?)?)></\1>")
_MARK = "\ue000"


def parse(data: bytes) -> ET.Element:
    """Parse C2 XML bytes (BOM tolerated) into an Element tree."""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    data = _EMPTY_PAIR.sub(lambda m: b"<" + m.group(1) + m.group(2) + b">" + _MARK.encode() + b"</" + m.group(1) + b">", data)
    # Comments must survive a round trip (uistate files carry one).
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    parser.feed(data)
    root = parser.close()
    for el in root.iter():
        if el.text == _MARK:
            el.text = ""
    return root


def _esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _write(el: ET.Element, depth: int, out: list[str], nl: str) -> None:
    def _tx(t: str) -> str:
        return _esc(t).replace("\n", nl)

    pad = "    " * depth
    if el.tag is ET.Comment:
        out.append(f"{pad}<!--{(el.text or '').replace(chr(10), nl)}-->")
        return
    attrs = "".join(f' {k}="{_esc(v)}"' for k, v in sorted(el.attrib.items()))
    children = list(el)
    text = el.text if el.text is not None and el.text.strip() != "" else None
    # C2 never mixes text and child elements; if it happens, keep the text.
    if not children:
        if text is None:
            if el.text is not None:  # "" (written as <a></a>) or whitespace C2 kept
                out.append(f"{pad}<{el.tag}{attrs}>{_tx(el.text)}</{el.tag}>")
            else:
                out.append(f"{pad}<{el.tag}{attrs} />")
        else:
            out.append(f"{pad}<{el.tag}{attrs}>{_tx(text)}</{el.tag}>")
        return
    out.append(f"{pad}<{el.tag}{attrs}>" + (_tx(text) if text else ""))
    for c in children:
        _write(c, depth + 1, out, nl)
    out.append(f"{pad}</{el.tag}>")


def serialize(root: ET.Element, newline: str = "\r\n", bom: bool = True) -> bytes:
    out: list[str] = [HEADER]
    _write(root, 0, out, newline)
    text = newline.join(out) + newline
    return ((BOM if bom else "") + text).encode("utf-8")


def detect_style(data: bytes) -> tuple[str, bool]:
    """Return (newline, has_bom) used by an existing file, to write it back alike."""
    bom = data.startswith(b"\xef\xbb\xbf")
    newline = "\r\n" if b"\r\n" in data[:4096] else "\n"
    return newline, bom


# ---- small helpers used by the model wrappers --------------------------------

def child_text(el: ET.Element, tag: str, default: str = "") -> str:
    c = el.find(tag)
    return c.text if c is not None and c.text is not None else default


def set_child_text(el: ET.Element, tag: str, value: str) -> ET.Element:
    c = el.find(tag)
    if c is None:
        c = ET.SubElement(el, tag)
    c.text = value
    return c
