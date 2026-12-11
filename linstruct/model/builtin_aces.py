"""Construct 2's built-in conditions/actions: System, and the "common" ones every
object gets (position, size, angle, appearance, instance variables, ...).

These live inside Construct2.exe rather than in any edittime.js. The ids, names
and parameter names below match what Construct 2 writes in project files (checked
against its bundled examples, real projects and the ACE list of the install's
language file), and the script names are the runtime's (system.js / commonace.js).
Descriptions are read from the user's install at run time (see c2lang.py); the
categories and display sentences here are Linstruct's own.

Parameter kinds: number, any (expression), string (text expression), cmp,
combo (options), object, layer, layout, variable (global/local), instvar,
group (event group name, as text), animation, key.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BParam:
    name: str
    kind: str = "any"
    options: tuple[str, ...] = ()
    default: str = ""


@dataclass(frozen=True)
class BAce:
    owner: str                # "System" or "common"
    kind: str                 # "condition" / "action"
    id: int
    name: str
    category: str
    display: str              # {0}.. params; {my} = object name
    params: tuple[BParam, ...] = ()
    trigger: bool = False
    fake_trigger: bool = False
    looping: bool = False
    not_invertible: bool = False
    static: bool = False      # cf_static: the runtime calls it once, not per instance
    needs: str = ""           # common ACEs: plugin capability (position/size/angle/appearance/zorder/instvar)
    script: str = ""          # runtime function name (cnds/acts), for the compiler


P = BParam
CMP = P("Comparison", "cmp", default="0")
VIS = P("Visibility", "combo", ("Invisible", "Visible"), "1")


def _c(owner, iid, name, cat, disp, *params, **kw):
    return BAce(owner, "condition", iid, name, cat, disp, tuple(params), **kw)


def _a(owner, iid, name, cat, disp, *params, **kw):
    return BAce(owner, "action", iid, name, cat, disp, tuple(params), **kw)


S, C = "System", "common"

BUILTIN: list[BAce] = [
    # ---- System conditions ----
    _c(S, -1, "Every tick", "General", "Every tick", script="EveryTick"),
    _c(S, -8, "Compare two values", "General", "{0} {1} {2}", P("First value"), CMP, P("Second value"), script="Compare"),
    _c(S, -4, "Trigger once while true", "General", "Trigger once", not_invertible=True, script="TriggerOnce"),
    _c(S, -22, "Else", "General", "Else", not_invertible=True, script="Else"),
    _c(S, -20, "Is on mobile device", "General", "Is on mobile device", script="IsMobile"),
    _c(S, -27, "Effects are supported", "General", "Effects are supported", script="EffectsSupported"),
    _c(S, -2, "On start of layout", "Start & end", "On start of layout", trigger=True, script="OnLayoutStart"),
    _c(S, -3, "On end of layout", "Start & end", "On end of layout", trigger=True, script="OnLayoutEnd"),
    _c(S, -25, "On loader layout complete", "Start & end", "On loader layout complete", trigger=True, script="OnLoadFinished"),
    _c(S, -6, "Every X seconds", "Time", "Every {0} seconds", P("Interval (seconds)", "number", default="1"),
       fake_trigger=True, script="Every"),
    _c(S, -7, "Compare time", "Time", "Time {0} {1} seconds", CMP, P("Time (seconds)", "number", default="0"), script="CompareTime"),
    _c(S, -14, "Compare variable", "Global & local variables", "{0} {1} {2}", P("Variable", "variable"), CMP, P("Value", default="0"),
       script="CompareVar"),
    _c(S, -10, "For", "Loops", "For \"{0}\" from {1} to {2}", P("Name", "string", default='""'), P("Start index", "number", default="0"),
       P("End index", "number", default="10"), looping=True, not_invertible=True, script="For"),
    _c(S, -11, "For Each", "Loops", "For each {0}", P("Object", "object"), looping=True, not_invertible=True, script="ForEach"),
    _c(S, -24, "For Each (ordered)", "Loops", "For each {0} ordered by {1} {2}", P("Object", "object"), P("Expression"),
       P("Order", "combo", ("ascending", "descending"), "0"), looping=True, not_invertible=True, script="ForEachOrdered"),
    _c(S, -12, "Repeat", "Loops", "Repeat {0} times", P("Count", "number", default="10"), looping=True, not_invertible=True,
       script="Repeat"),
    _c(S, -23, "While", "Loops", "While", looping=True, not_invertible=True, script="While"),
    _c(S, -19, "Pick all", "Pick instances", "Pick all {0}", P("Object", "object"), script="PickAll"),
    _c(S, -13, "Pick nth instance", "Pick instances", "Pick {0} instance {1}", P("Object", "object"), P("Instance", "number", default="0"),
       script="PickNth"),
    _c(S, -16, "Pick random instance", "Pick instances", "Pick a random {0} instance", P("Object", "object"), script="PickRandom"),
    _c(S, -33, "Pick by comparison", "Pick instances", "Pick {0} where {1} {2} {3}", P("Object", "object"), P("Expression"), CMP,
       P("Value", default="0"), script="PickByComparison"),
    _c(S, -36, "Pick overlapping point", "Pick instances", "Pick {0} overlapping point ({1}, {2})", P("Object", "object"),
       P("X", "number", default="0"), P("Y", "number", default="0"), script="PickOverlappingPoint"),
    _c(S, -9, "Layer is visible", "Layers", "Layer {0} is visible", P("Layer", "layer", default="0"), script="LayerVisible"),
    _c(S, -17, "Compare opacity", "Layers", "Layer {0} opacity {1} {2}", P("Layer", "layer", default="0"), CMP,
       P("Opacity", "number", default="100"), script="LayerCmpOpacity"),
    _c(S, -15, "Is group active", "General", "Event group {0} is active", P("Group name", "group", default='""'),
       script="IsGroupActive"),
    _c(S, -18, "Is in preview", "General", "Running in preview", script="IsPreview"),
    _c(S, -26, "On canvas snapshot", "Canvas snapshot", "On canvas snapshot", trigger=True, script="OnCanvasSnapshot"),
    _c(S, -28, "On save complete", "Save & load", "On save complete", trigger=True, script="OnSaveComplete"),
    _c(S, -29, "On load complete", "Save & load", "On load complete", trigger=True, script="OnLoadComplete"),
    _c(S, -30, "On load failed", "Save & load", "On load failed", trigger=True, script="OnLoadFailed"),

    # ---- System actions ----
    _a(S, -9, "Set value", "Global & local variables", "Set {0} to {1}", P("Variable", "variable"), P("Value", default="0"),
       script="SetVar"),
    _a(S, -10, "Add to", "Global & local variables", "Add {1} to {0}", P("Variable", "variable"), P("Value", default="1"),
       script="AddVar"),
    _a(S, -11, "Subtract from", "Global & local variables", "Subtract {1} from {0}", P("Variable", "variable"),
       P("Value", default="1"), script="SubVar"),
    _a(S, -21, "Reset global variables", "Global & local variables", "Reset global variables", script="ResetGlobals"),
    _a(S, -3, "Create object", "General", "Create {0} on layer {1} at ({2}, {3})", P("Object to create", "object"),
       P("Layer", "layer", default="0"), P("X", "number", default="0"), P("Y", "number", default="0"), script="CreateObject"),
    _a(S, -46, "Recreate initial objects", "General", "Recreate initial {0} from ({1}, {2}) to ({3}, {4})", P("Object", "object"),
       P("From X", "number", default="0"), P("From Y", "number", default="0"), P("To X", "number", default="0"),
       P("To Y", "number", default="0"), script="RecreateInitialObjects"),
    _a(S, -12, "Set group active", "General", "{1} group {0}", P("Group name", "group", default='""'),
       P("State", "combo", ("Deactivate", "Activate", "Toggle"), "1"), script="SetGroupActive"),
    _a(S, -16, "Wait", "Time", "Wait {0} seconds", P("Seconds", "number", default="1"), script="Wait"),
    _a(S, -13, "Set time scale", "Time scale", "Change time scale to {0}", P("Time scale", "number", default="1"),
       script="SetTimescale"),
    _a(S, -14, "Set object time scale", "Time scale", "Set {0} time scale to {1}", P("Object", "object"),
       P("Time scale", "number", default="1"), script="SetObjectTimescale"),
    _a(S, -15, "Restore object time scale", "Time scale", "Restore {0} time scale", P("Object", "object"),
       script="RestoreObjectTimescale"),
    _a(S, -24, "Stop loop", "Loops", "Stop loop", script="StopLoop"),
    _a(S, -2, "Go to layout", "Layout", "Go to {0}", P("Layout", "layout"), script="GoToLayout"),
    _a(S, -25, "Go to layout (by name)", "Layout", "Go to layout {0}", P("Layout", "string", default='""'),
       script="GoToLayoutByName"),
    _a(S, -26, "Restart layout", "Layout", "Restart layout", script="RestartLayout"),
    _a(S, -20, "Set layout scale", "Layout", "Set layout scale to {0}", P("Scale", "number", default="1"), script="SetLayoutScale"),
    _a(S, -22, "Set layout angle", "Layout", "Set layout angle to {0} degrees", P("Angle", "number", default="0"),
       script="SetLayoutAngle"),
    _a(S, -29, "Set layout effect enabled", "Layout", "{0} layout effect {1}", P("Mode", "combo", ("Disable", "Enable"), "1"),
       P("Effect", "string", default='""'), script="SetLayoutEffectEnabled"),
    _a(S, -31, "Set layout effect parameter", "Layout", "Set layout effect {0} parameter {1} to {2}", P("Effect", "string", default='""'),
       P("Parameter index", "number", default="0"), P("Value", default="0"), script="SetLayoutEffectParam"),
    _a(S, -4, "Set layer visible", "Layers", "Set layer {0} {1}", P("Layer", "layer", default="0"), VIS, script="SetLayerVisible"),
    _a(S, -18, "Set layer opacity", "Layers", "Set layer {0} opacity to {1}", P("Layer", "layer", default="0"),
       P("Opacity", "number", default="100"), script="SetLayerOpacity"),
    _a(S, -17, "Set layer scale", "Layers", "Set layer {0} scale to {1}", P("Layer", "layer", default="0"),
       P("Scale", "number", default="1"), script="SetLayerScale"),
    _a(S, -19, "Set scale rate", "Layers", "Layer {0}: scale rate {1}", P("Layer", "layer", default="0"),
       P("Scale rate", "number", default="1"), script="SetLayerScaleRate"),
    _a(S, -23, "Set layer angle", "Layers", "Layer {0}: rotate to {1}°", P("Layer", "layer", default="0"),
       P("Angle", "number", default="0"), script="SetLayerAngle"),
    _a(S, -7, "Scroll to position", "Scrolling", "Scroll to ({0}, {1})", P("X", "number", default="0"), P("Y", "number", default="0"),
       script="Scroll"),
    _a(S, -5, "Scroll to X", "Scrolling", "Scroll horizontally to {0}", P("X", "number", default="0"), script="ScrollX"),
    _a(S, -6, "Scroll to Y", "Scrolling", "Scroll vertically to {0}", P("Y", "number", default="0"), script="ScrollY"),
    _a(S, -8, "Scroll to object", "Scrolling", "Scroll to {0}", P("Object", "object"), script="ScrollToObject"),
    _a(S, -36, "Save", "Save & load", "Save game to slot {0}", P("Slot", "string", default='""'), script="SaveState"),
    _a(S, -37, "Load", "Save & load", "Load game from slot {0}", P("Slot", "string", default='""'), script="LoadState"),
    _a(S, -27, "Snapshot canvas", "Canvas snapshot", "Snapshot canvas ({0}, quality {1})", P("Format", "combo", ("PNG", "JPEG"), "0"),
       P("JPEG quality", "number", default="75"), script="SnapshotCanvas"),

    # ---- common conditions ----
    _c(C, -1, "Compare X", "Size & Position", "{my} X {0} {1}", CMP, P("X co-ordinate", "number", default="0"),
       needs="position", script="CompareX"),
    _c(C, -2, "Compare Y", "Size & Position", "{my} Y {0} {1}", CMP, P("Y co-ordinate", "number", default="0"),
       needs="position", script="CompareY"),
    _c(C, -3, "Is on-screen", "Size & Position", "{my} is on-screen", needs="position", script="IsOnScreen"),
    _c(C, -4, "Is outside layout", "Size & Position", "{my} is outside layout", needs="position", script="IsOutsideLayout"),
    _c(C, -15, "Pick nearest/furthest", "Size & Position", "Pick {0} {my} to ({1}, {2})",
       P("Which", "combo", ("nearest", "furthest"), "0"), P("X", "number", default="0"), P("Y", "number", default="0"),
       needs="position", static=True, script="PickDistance"),
    _c(C, -5, "Compare width", "Size & Position", "{my} width {0} {1}", CMP, P("Width", "number", default="0"),
       needs="size", script="CompareWidth"),
    _c(C, -6, "Compare height", "Size & Position", "{my} height {0} {1}", CMP, P("Height", "number", default="0"),
       needs="size", script="CompareHeight"),
    _c(C, -11, "Is within angle", "Angle", "{my} angle is within {0}° of {1}°", P("Within", "number", default="45"),
       P("Angle", "number", default="0"), needs="angle", script="AngleWithin"),
    _c(C, -12, "Is clockwise from", "Angle", "{my} angle is clockwise of {0}°", P("Angle", "number", default="0"),
       needs="angle", script="IsClockwiseFrom"),
    _c(C, -13, "Is between angles", "Angle", "{my} angle is between {0}° and {1}°", P("First angle", "number", default="0"),
       P("Second angle", "number", default="90"), needs="angle", script="IsBetweenAngles"),
    _c(C, -16, "Is on layer", "Z Order", "{my} on layer {0}", P("Layer", "layer", default="0"), needs="zorder",
       script="IsOnLayer"),
    _c(C, -17, "Pick top/bottom", "Z Order", "Pick the {0} {my}", P("Which", "combo", ("top", "bottom"), "0"),
       needs="zorder", static=True, script="PickTopBottom"),
    _c(C, -7, "Compare instance variable", "Instance variables", "{my} {0} {1} {2}", P("Instance variable", "instvar"), CMP,
       P("Value", default="0"), needs="instvar", script="CompareInstanceVar"),
    _c(C, -8, "Is boolean instance variable set", "Instance variables", "{my} {0} is set", P("Instance variable", "instvar"),
       needs="instvar", script="IsBoolInstanceVarSet"),
    _c(C, -20, "Pick highest/lowest", "Instance variables", "Pick {my} with {0} {1}", P("Which", "number", default="0"),
       P("Instance variable", "instvar"), needs="instvar", static=True, script="PickInstVarHiLow"),
    _c(C, -9, "Is visible", "Appearance", "{my} is visible", needs="appearance", script="IsVisible"),
    _c(C, -10, "Compare opacity", "Appearance", "{my} opacity {0} {1}", CMP, P("Opacity", "number", default="100"),
       needs="appearance", script="CompareOpacity"),
    _c(C, -14, "Pick by unique ID", "Misc", "{my} pick instance with UID {0}", P("Unique ID", "number", default="0"),
       static=True, script="PickByUID"),
    _c(C, -18, "On created", "Misc", "On {my} created", trigger=True, script="OnCreated"),
    _c(C, -19, "On destroyed", "Misc", "On {my} destroyed", trigger=True, script="OnDestroyed"),

    # ---- common actions ----
    _a(C, -1, "Set X", "Size & Position", "Set {my} X to {0}", P("X", "number", default="0"), needs="position", script="SetX"),
    _a(C, -2, "Set Y", "Size & Position", "Set {my} Y to {0}", P("Y", "number", default="0"), needs="position", script="SetY"),
    _a(C, -3, "Set position", "Size & Position", "Set {my} position to ({0}, {1})", P("X", "number", default="0"),
       P("Y", "number", default="0"), needs="position", script="SetPos"),
    _a(C, -4, "Set position to another object", "Size & Position", "Set {my} position to {0} (image point {1})",
       P("Object", "object"), P("Image point (optional)", "any", default="0"), needs="position", script="SetPosToObject"),
    _a(C, -17, "Move forward", "Size & Position", "Move {my} forward {0} pixels", P("Distance", "number", default="10"),
       needs="position", script="MoveForward"),
    _a(C, -23, "Move at angle", "Size & Position", "Move {my} {1} pixels at angle {0}", P("Angle", "number", default="0"),
       P("Distance", "number", default="10"), needs="position", script="MoveAtAngle"),
    _a(C, -5, "Set width", "Size & Position", "Set {my} width to {0}", P("Width", "number", default="100"), needs="size",
       script="SetWidth"),
    _a(C, -6, "Set height", "Size & Position", "Set {my} height to {0}", P("Height", "number", default="100"), needs="size",
       script="SetHeight"),
    _a(C, -7, "Set size", "Size & Position", "Set {my} size to ({0}, {1})", P("Width", "number", default="100"),
       P("Height", "number", default="100"), needs="size", script="SetSize"),
    _a(C, -8, "Set angle", "Angle", "Set {my} angle to {0} degrees", P("Angle", "number", default="0"), needs="angle",
       script="SetAngle"),
    _a(C, -18, "Rotate clockwise", "Angle", "Rotate {my} {0} degrees clockwise", P("Degrees", "number", default="10"),
       needs="angle", script="RotateClockwise"),
    _a(C, -19, "Rotate counter-clockwise", "Angle", "Rotate {my} {0} degrees counter-clockwise", P("Degrees", "number", default="10"),
       needs="angle", script="RotateCounterclockwise"),
    _a(C, -20, "Rotate toward angle", "Angle", "Rotate {my} {0} degrees toward {1}", P("Degrees", "number", default="10"),
       P("Angle", "number", default="0"), needs="angle", script="RotateTowardAngle"),
    _a(C, -21, "Rotate toward position", "Angle", "Rotate {my} {0} degrees toward ({1}, {2})", P("Degrees", "number", default="10"),
       P("X", "number", default="0"), P("Y", "number", default="0"), needs="angle", script="RotateTowardPosition"),
    _a(C, -22, "Set angle toward position", "Angle", "Set {my} angle toward ({0}, {1})", P("X", "number", default="0"),
       P("Y", "number", default="0"), needs="angle", script="SetTowardPosition"),
    _a(C, -10, "Set value", "Instance variables", "Set {my} {0} to {1}", P("Instance variable", "instvar"), P("Value", default="0"),
       needs="instvar", script="SetInstanceVar"),
    _a(C, -11, "Add to", "Instance variables", "Add {1} to {my} {0}", P("Instance variable", "instvar"), P("Value", default="1"),
       needs="instvar", script="AddInstanceVar"),
    _a(C, -12, "Subtract from", "Instance variables", "Subtract {1} from {my} {0}", P("Instance variable", "instvar"),
       P("Value", default="1"), needs="instvar", script="SubInstanceVar"),
    _a(C, -13, "Set boolean", "Instance variables", "Set {my} {0} to {1}", P("Instance variable", "instvar"),
       P("Value", "combo", ("false", "true"), "1"), needs="instvar", script="SetBoolInstanceVar"),
    _a(C, -14, "Toggle boolean", "Instance variables", "{my}: flip {0}", P("Instance variable", "instvar"),
       needs="instvar", script="ToggleBoolInstanceVar"),
    _a(C, -15, "Set visible", "Appearance", "Set {my} {0}", VIS, needs="appearance", script="SetVisible"),
    _a(C, -16, "Set opacity", "Appearance", "Set {my} opacity to {0}", P("Opacity", "number", default="100"), needs="appearance",
       script="SetOpacity"),
    _a(C, -24, "Move to top", "Z Order", "Move {my} to top of layer", needs="zorder", script="MoveToTop"),
    _a(C, -25, "Move to bottom", "Z Order", "Send {my} to the back of its layer", needs="zorder", script="MoveToBottom"),
    _a(C, -26, "Move to layer", "Z Order", "Move {my} to layer {0}", P("Layer", "layer", default="0"), needs="zorder",
       script="MoveToLayer"),
    _a(C, -9, "Destroy", "Misc", "Destroy {my}", script="Destroy"),
]

_INDEX = {(b.owner, b.kind, b.id): b for b in BUILTIN}
_BY_NAME = {(b.owner, b.kind, b.name): b for b in BUILTIN}


def get(owner: str, kind: str, iid: int) -> BAce | None:
    return _INDEX.get((owner, kind, iid))


def by_name(owner: str, kind: str, name: str) -> BAce | None:
    return _BY_NAME.get((owner, kind, name))


def system(kind: str) -> list[BAce]:
    return [b for b in BUILTIN if b.owner == "System" and b.kind == kind]


# plugin flags (edittime pf_*) that enable each group of common ACEs
_PF = {"position": 1 << 2, "size": 1 << 3, "angle": 1 << 4, "appearance": 1 << 5, "zorder": 1 << 8}


def common_for(kind: str, plugin_flags: int | None, has_instvars: bool, is_world: bool) -> list[BAce]:
    """Common ACEs an object type gets, from its plugin's flags (None = unknown: offer all)."""
    out = []
    for b in BUILTIN:
        if b.owner != "common" or b.kind != kind:
            continue
        if b.needs == "instvar":
            if not has_instvars:
                continue
        elif b.needs:
            if plugin_flags is not None and not plugin_flags & _PF[b.needs]:
                continue
        elif not is_world and b.script in ("PickByUID",):
            pass
        out.append(b)
    return out
