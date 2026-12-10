"""Readable sentences for Construct 2's built-in "System" conditions/actions.

System ACEs live inside Construct2.exe, not in any edittime.js, so the plugin
catalog never has them. These templates are Linstruct's own wording, keyed by
the `name` Construct 2 writes next to every condition/action.

Template syntax: {0} is parameter 0; {1:cmp} shows a comparison symbol;
{1:Off|On} maps a combo index to a word. Only combos whose option order is
certain are mapped; anything unknown falls back to the raw values.
"""
from __future__ import annotations

import re

from .aces import CMP

CONDITIONS = {
    "Every tick": "Every tick",
    "On start of layout": "On start of layout",
    "On end of layout": "On end of layout",
    "On loader layout complete": "On loader layout complete",
    "Else": "Else",
    "Trigger once while true": "Trigger once",
    "While": "While",
    "Is on mobile device": "Is on mobile device",
    "Compare variable": "{0} {1:cmp} {2}",
    "Compare two values": "{0} {1:cmp} {2}",
    "Compare time": "Time {0:cmp} {1}",
    "Every X seconds": "Every {0} seconds",
    "Layer is visible": "Layer {0} is visible",
    "For Each": "For each {0}",
    "For Each (ordered)": "For each {0}, ordered by {1}",
    "For": "For {0} from {1} to {2}",
    "Repeat": "Repeat {0} times",
    "Pick nth instance": "Pick {0} instance {1}",
    "Pick all": "Pick all {0}",
    "Pick random instance": "Pick a random {0}",
    "Pick by comparison": "Pick {0} where {1} {2:cmp} {3}",
    "Pick by evaluate": "Pick {0} where {1}",
    "Is group active": "Group {0} is active",
    "Is between values": "{1} ≤ {0} ≤ {2}",
    "Compare boolean eventvar": "{0} is true",
}

ACTIONS = {
    "Set value": "Set {0} to {1}",
    "Add to": "Add {1} to {0}",
    "Subtract from": "Subtract {1} from {0}",
    "Set boolean": "Set {0} to {1:false|true}",
    "Toggle boolean": "Toggle {0}",
    "Create object": "Create {0} on layer {1} at ({2}, {3})",
    "Go to layout": "Go to {0}",
    "Go to layout (by name)": "Go to layout {0}",
    "Restart layout": "Restart layout",
    "Next layout": "Go to next layout",
    "Previous layout": "Go to previous layout",
    "Set layer visible": "Set layer {0} {1:invisible|visible}",
    "Set layer opacity": "Set layer {0} opacity to {1}",
    "Set layer scale": "Set layer {0} scale to {1}",
    "Set layer angle": "Set layer {0} angle to {1}",
    "Set layer background color": "Set layer {0} background to {1}",
    "Set object time scale": "Set {0} time scale to {1}",
    "Restore object time scale": "Restore {0} time scale",
    "Set time scale": "Set time scale to {0}",
    "Wait": "Wait {0} seconds",
    "Stop loop": "Stop loop",
    "Reset global variables": "Reset global variables",
    "Set group active": "{1:Deactivate|Activate|Toggle} group {0}",
    "Scroll to X": "Scroll to X {0}",
    "Scroll to Y": "Scroll to Y {0}",
    "Scroll to position": "Scroll to ({0}, {1})",
    "Scroll to object": "Scroll to {0}",
    "Set layout scale": "Set layout scale to {0}",
    "Set layout angle": "Set layout angle to {0}",
}

_FIELD = re.compile(r"\{(\d+)(?::([^}]*))?\}")


def _fmt(tpl: str, params: list[str]) -> str | None:
    def sub(m: re.Match) -> str:
        i = int(m.group(1))
        if i >= len(params):
            raise IndexError
        raw, spec = params[i], m.group(2)
        if spec == "cmp":
            try:
                return CMP[int(raw)]
            except (ValueError, IndexError):
                return raw
        if spec:
            opts = spec.split("|")
            try:
                return opts[int(raw)]
            except (ValueError, IndexError):
                return raw
        return raw
    try:
        return _FIELD.sub(sub, tpl)
    except IndexError:
        return None   # parameter count differs from what we expect: show raw


def system_text(kind: str, name: str, params: list[str]) -> str | None:
    tpl = (CONDITIONS if kind == "condition" else ACTIONS).get(name)
    return _fmt(tpl, params) if tpl is not None else None


def generic_text(name: str, params: list[tuple[str, str]]) -> str:
    """Fallback for plugin ACEs when no catalog is loaded: keep C2's name, but
    write `a, <cmp index>, b` as `a ≥ b` using the param names C2 stores."""
    if not params:
        return name
    names = [n for n, _ in params]
    vals = [v for _, v in params]
    if "Comparison" in names:
        k = names.index("Comparison")
        try:
            sym = CMP[int(vals[k])]
        except (ValueError, IndexError):
            sym = vals[k]
        left, right = vals[:k], vals[k + 1:]
        if left and right:
            subject = ", ".join(left)
            return f"{name}: {subject} {sym} {', '.join(right)}"
        if right:   # e.g. "Compare progress", [cmp, value] -> "Compare progress > 0"
            return f"{name} {sym} {', '.join(right)}"
        vals[k] = sym
    return f"{name}: {', '.join(vals)}"
