"""Assemble a runnable HTML5 game folder from a compiled project.

Everything that runs comes from the user's own Construct 2 install
(exporters/html5: the runtime, the plugins' and behaviors' runtime scripts and
the page templates; effects/: the WebGL shaders).  Linstruct only writes the
project data (data.js), the object reference table (objrefs.js) and copies the
project's images, sounds and files.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..model.aces import Catalog
from ..model.project import Project
from .compiler import Build, Compiler, CompileError, data_js, objrefs_js

# runtime scripts, in the order Construct 2 loads them
CORE = ["common_prelude.js", "glwrap.js", "preview.js", "layout.js", "eveng.js", "expressions.js", "system.js",
        "commonace.js"]
JQUERY = "jquery-3.4.1.min.js"
ICON_SIZES = (16, 32, 114, 128, 256)


class BuildError(Exception):
    pass


@dataclass
class Html5Build:
    out: Path
    build: Build
    files: list[str] = field(default_factory=list)      # written, relative to out
    warnings: list[str] = field(default_factory=list)


def exporter_dir(install: str | Path) -> Path:
    d = Path(install) / "exporters" / "html5"
    if not (d / "preview.js").is_file():
        raise BuildError(f"No Construct 2 HTML5 exporter found in {install} (expected exporters/html5/preview.js).")
    return d


def find_java() -> str | None:
    return shutil.which("java")


# ---- page templates ---------------------------------------------------------------------------------

def no_placeholders(src: str) -> str:
    """The runtime's {{{splash-...}}} image slots (Construct 2 fills them with its own logos) stay empty."""
    return re.sub(r"\{\{\{splash-[a-z0-9-]+\}\}\}", "", src)


def copy_script(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8", errors="surrogateescape")
    if "{{{" in text:
        dst.write_text(no_placeholders(text), encoding="utf-8", errors="surrogateescape", newline="")
    else:
        shutil.copyfile(src, dst)


def fill(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\{([a-z-]+)\}", lambda m: values.get(m.group(1), m.group(0)), template)


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig", errors="replace")


def write_text(p: Path, s: str, bom: bool = False) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(("\ufeff" if bom else "") + s, encoding="utf-8", newline="\n")


def dependency_tags(deps: list[str]) -> tuple[str, str]:
    css = "".join(f'\t<link rel="stylesheet" type="text/css" href="{Path(d).name}" />\n'
                  for d in deps if d.lower().endswith(".css"))
    js = "".join(f'\t<script src="{Path(d).name}"></script>\n' for d in deps if d.lower().endswith(".js"))
    return css, js


# ---- effects ----------------------------------------------------------------------------------------

def shaders_js(install: Path, effect_ids: list[str], warnings: list[str]) -> str:
    out = ["cr.shaders = {};"]
    for eid in effect_ids:
        d = install / "effects"
        fx, xml = d / f"{eid}.fx", d / f"{eid}.xml"
        if not fx.is_file() or not xml.is_file():
            warnings.append(f"Effect '{eid}' is not in your Construct 2 install (effects/); it will be skipped.")
            continue
        try:
            root = ET.fromstring(read_text(xml).encode("utf-8"))
        except ET.ParseError:
            warnings.append(f"Effect '{eid}': unreadable {xml.name}")
            continue

        def flag(tag):
            return (root.findtext(tag) or "").strip().lower() == "true"

        def num(tag):
            try:
                return float((root.findtext(tag) or "0").strip())
            except ValueError:
                return 0
        params = [[(p.findtext("uniform") or "").strip(), 0, 1 if (p.findtext("type") or "").strip() == "percent" else 0]
                  for p in root.iter("param")]
        entry = {"src": read_text(fx), "extendBoxHorizontal": num("extend-box-horizontal"),
                 "extendBoxVertical": num("extend-box-vertical"), "crossSampling": flag("cross-sampling"),
                 "preservesOpaqueness": flag("preserves-opaqueness"), "animated": flag("animated"),
                 "parameters": params}
        out.append(f"cr.shaders[{json.dumps(eid)}] = {json.dumps(entry)};")
    return "\n".join(out) + "\n"


def used_effects(build: Build) -> list[str]:
    ids: list[str] = []

    def add(e):
        if e and e not in ids:
            ids.append(e)
    pm = build.data["project"]
    for t in pm[3]:
        for e in t[12] or []:
            add(e[0])
    for lay in pm[5]:
        for e in lay[8] or []:
            add(e[0])
        for ly in lay[6]:
            for e in ly[15] or []:
                add(e[0])
    return ids


# ---- addons -----------------------------------------------------------------------------------------

def addon_scripts(cat: Catalog, build: Build) -> list[tuple[Path, str]]:
    """(source file, preview file name) for every plugin and behavior script, plugins first."""
    out = []
    for kind, ids, suffix in (("plugin", build.plugins, "plugin"), ("behavior", build.behaviors, "behavior")):
        store = cat.plugins if kind == "plugin" else cat.behaviors
        for aid in ids:
            d = Path(store[aid].settings["_dir"])
            if (d / "common.js").is_file():
                out.append((d / "common.js", f"{aid}_common.js"))
            if not (d / "runtime.js").is_file():
                raise BuildError(f"The {kind} '{aid}' has no runtime.js in {d}.")
            out.append((d / "runtime.js", f"{aid}_{suffix}.js"))
    return out


def dependency_files(cat: Catalog, build: Build) -> list[Path]:
    out = []
    for pid in build.plugins:
        d = Path(cat.plugins[pid].settings["_dir"])
        for dep in (cat.plugins[pid].settings.get("dependency") or "").split(";"):
            dep = dep.strip()
            if dep and (d / dep).is_file():
                out.append(d / dep)
    return out


# ---- writing ----------------------------------------------------------------------------------------

def write_assets(proj: Project, build: Build, out: Path, written: list[str]) -> None:
    for name, data in build.generated.items():
        dst = out / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        written.append(name)
    for a in build.images + build.media + build.files:
        data = proj.files.get(a.src)
        if data is None:
            continue
        dst = out / a.out
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        written.append(a.out)


def title_of(proj: Project) -> str:
    from ..model.c2 import C2Project
    from ..model.xmlio import child_text
    return child_text(C2Project(proj).root, "name", "New project")


def is_fullscreen(build: Build) -> bool:
    return bool(build.data["project"][12])


def build_preview(proj: Project, cat: Catalog, install: str | Path, out: Path, *, first_layout: str | None = None,
                  debug: bool = False) -> Html5Build:
    """Preview folder like Construct 2's: separate runtime scripts, preview.html (+ debug.html)."""
    ex = exporter_dir(install)
    try:
        build = Compiler(proj, cat, export=False, first_layout=first_layout).compile()
    except CompileError as e:
        raise BuildError(str(e)) from None
    out.mkdir(parents=True, exist_ok=True)
    res = Html5Build(out, build, warnings=list(build.warnings))
    w = res.files

    for name in [JQUERY, "preview_prelude.js"] + CORE:
        copy_script(ex / name, out / name)
        w.append(name)
    scripts = addon_scripts(cat, build)
    for src, name in scripts:
        shutil.copyfile(src, out / name)
        w.append(name)
    deps = dependency_files(cat, build)
    for d in deps:
        shutil.copyfile(d, out / d.name)
        w.append(d.name)
    write_text(out / "shaders.js", shaders_js(Path(install), used_effects(build), res.warnings), bom=True)
    write_text(out / "objrefs.js", objrefs_js(build.objrefs).lstrip("\ufeff"), bom=True)
    write_text(out / "data.js", data_js(build).lstrip("\ufeff"), bom=True)
    w += ["shaders.js", "objrefs.js", "data.js"]
    write_assets(proj, build, out, w)

    title = title_of(proj)
    width, height = build.data["project"][10], build.data["project"][11]
    css, js = dependency_tags([d.name for d in deps])
    plugin_tags = "".join(f'\t<script src="{name}"></script>\n' for _, name in scripts)
    tpl = ex / "templates" / ("preview-fs.html" if is_fullscreen(build) else "preview.html")
    write_text(out / "preview.html", fill(read_text(tpl), {
        "title": f"{title} (preview)", "width": str(width), "height": str(height),
        "cssdependencies": css, "dependencies": js, "plugin-scripts": plugin_tags}), bom=True)
    w.append("preview.html")
    if debug:
        write_text(out / "debug.html", fill(read_text(ex / "templates" / "preview-debug.html"),
                                            {"title": f"{title} (debug)"}), bom=True)
        for name in ("debugger.js", "debugger.css"):
            shutil.copyfile(ex / name, out / name)
        for png in (ex / "icons").glob("debugger-*.png"):
            shutil.copyfile(png, out / png.name)
        w += ["debug.html", "debugger.js", "debugger.css"]
    return res


# ---- export -----------------------------------------------------------------------------------------

_ID_CHAR = re.compile(r"[\w$]")


def _scan(src: str):
    """Yield (kind, text) chunks of JavaScript: 'code', 'str', 'comment', 'regex'."""
    i, n = 0, len(src)
    start = 0
    last_sig = ""            # last significant code character (to tell a regex from a division)
    last_word = ""
    while i < n:
        c = src[i]
        if c in "\"'`":
            if start < i:
                yield "code", src[start:i]
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            yield "str", src[i:j + 1]
            i = start = j + 1
            last_sig, last_word = c, ""
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            if start < i:
                yield "code", src[start:i]
            j = src.find("\n", i)
            j = n if j < 0 else j
            yield "comment", src[i:j]
            i = start = j
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            if start < i:
                yield "code", src[start:i]
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            yield "comment", src[i:j]
            i = start = j
            continue
        if c == "/" and ((not last_sig or last_sig in "(,=:[!&|?{};+-*%<>~^") or last_word in ("return", "typeof", "case", "in",
                                                                                     "of", "new", "delete", "void")):
            if start < i:
                yield "code", src[start:i]
            j, in_class = i + 1, False
            while j < n and src[j] != "\n":
                ch = src[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            j += 1
            while j < n and _ID_CHAR.match(src[j]):
                j += 1
            yield "regex", src[i:j]
            i = start = j
            last_sig, last_word = ")", ""
            continue
        if not c.isspace():
            if _ID_CHAR.match(c):
                j = i
                while j < n and _ID_CHAR.match(src[j]):
                    j += 1
                last_word = src[i:j]
                last_sig = "a"
                i = j
                continue
            last_sig, last_word = c, ""
        i += 1
    if start < n:
        yield "code", src[start:]


def _strip_calls(code_chunks: list[tuple[str, str]], names: tuple[str, ...]) -> list[tuple[str, str]]:
    """Replace calls like assert2(...) / log(...) (debug helpers missing outside preview) by nothing."""
    text = "".join(t for _, t in code_chunks)
    kinds = []
    for k, t in code_chunks:
        kinds.extend([k] * len(t))
    pat = re.compile(r"(?<![\w$.])(" + "|".join(names) + r")\s*\(")
    out, pos = [], 0
    for m in pat.finditer(text):
        if m.start() < pos or kinds[m.start()] != "code":
            continue
        depth, j = 0, m.end() - 1
        while j < len(text):
            if kinds[j] == "code":
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        out.append(text[pos:m.start()])
        pos = j + 1
    out.append(text[pos:])
    return [("code", "".join(out))]


def export_script(src: str) -> str:
    """A runtime source prepared for the exported c2runtime.js, as Construct 2 does: preview-only code,
    comments and the preview debugging calls removed."""
    src = no_placeholders(src.lstrip("\ufeff"))
    src = re.sub(r"/\*\*BEGIN-PREVIEWONLY\*\*/.*?/\*\*END-PREVIEWONLY\*\*/", "", src, flags=re.S)
    src = "\n".join(l for l in src.split("\n") if "/**PREVIEWONLY**/" not in l)
    chunks = [(k, t) for k, t in _scan(src) if k != "comment"]
    text = "".join(t for _, t in _strip_calls(chunks, ("assert2", "log")))
    lines = [l.rstrip() for l in text.replace("\r\n", "\n").split("\n")]
    return "\n".join(l for l in lines if l.strip() and l.strip() != '"use strict";') + "\n"


def c2runtime_js(install: Path, cat: Catalog, build: Build, effects_js: str) -> str:
    ex = exporter_dir(install)
    parts = ["// Generated by Linstruct from the Construct 2 HTML5 runtime\n", '"use strict";\n']
    for name in CORE:
        parts.append(export_script(read_text(ex / name)))
    parts.append(effects_js)
    for src, _ in addon_scripts(cat, build):
        parts.append(export_script(read_text(src)))
    parts.append(objrefs_js(build.objrefs).lstrip("\ufeff"))
    return "".join(parts)


def closure_compile(install: Path, script: Path, out: Path, *, advanced: bool = True,
                    java: str | None = None) -> tuple[bool, str]:
    """Minify (and with advanced=True, obfuscate) with the Closure Compiler shipped in the install."""
    java = java or find_java()
    ex = exporter_dir(install)
    jar = ex / "tools" / "closure" / "compiler.jar"
    if not java:
        return False, "Java was not found, so the script could not be minified."
    if not jar.is_file():
        return False, f"{jar} is missing, so the script could not be minified."
    cmd = [java, "-jar", str(jar), "--compilation_level", "ADVANCED_OPTIMIZATIONS" if advanced else "SIMPLE_OPTIMIZATIONS",
           "--language_in", "ECMASCRIPT5", "--warning_level", "QUIET",
           "--externs", str(ex / "c2-externs.js"), "--externs", str(ex / "jquery-externs.js"),
           "--js", str(script), "--js_output_file", str(out)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"The Closure Compiler failed to run: {e}"
    if p.returncode != 0 or not out.is_file():
        return False, (p.stderr or p.stdout or "Closure Compiler failed").strip()[-2000:]
    return True, (p.stderr or "").strip()


def build_export(proj: Project, cat: Catalog, install: str | Path, out: Path, *, minify: bool = False,
                 obfuscate: bool = False, spritesheets: bool = True, progress=None) -> Html5Build:
    """Web (HTML5) export with Construct 2's page template; optional Closure minify/obfuscation."""
    install = Path(install)
    ex = exporter_dir(install)

    def step(msg):
        if progress:
            progress(msg)
    step("Compiling project")
    try:
        build = Compiler(proj, cat, export=True, rename_types=True).compile()
    except CompileError as e:
        raise BuildError(str(e)) from None
    if spritesheets:
        step("Packing sprite sheets")
        from .spritesheet import pack
        build.warnings += pack(proj, build)
    out.mkdir(parents=True, exist_ok=True)
    res = Html5Build(out, build, warnings=list(build.warnings))
    w = res.files
    step("Writing images and sounds")
    write_assets(proj, build, out, w)
    shutil.copyfile(ex / JQUERY, out / JQUERY)
    w.append(JQUERY)
    deps = dependency_files(cat, build)
    for d in deps:
        shutil.copyfile(d, out / d.name)
        w.append(d.name)
    for name in ("offlineClient.js", "sw.js"):
        if (ex / name).is_file():
            shutil.copyfile(ex / name, out / name)
            w.append(name)
    names = {Path(a.out).name.lower() for a in build.files}
    for size in ICON_SIZES:
        name = f"icon-{size}.png"
        if name not in names and (ex / "icons" / f"icon_{size}.png").is_file():
            shutil.copyfile(ex / "icons" / f"icon_{size}.png", out / name)
            w.append(name)
    if "loading-logo.png" not in names and (ex / "icons" / "loading-logo.png").is_file():
        shutil.copyfile(ex / "icons" / "loading-logo.png", out / "loading-logo.png")
        w.append("loading-logo.png")

    step("Writing data")
    write_text(out / "data.js", data_js(build).lstrip("\ufeff"), bom=True)
    w.append("data.js")
    step("Building the runtime script")
    script = c2runtime_js(install, cat, build, shaders_js(install, used_effects(build), res.warnings))
    write_text(out / "c2runtime.js", script, bom=True)
    w.append("c2runtime.js")
    if minify or obfuscate:
        step("Minifying the script (Closure Compiler)" + (", obfuscating" if obfuscate else ""))
        with tempfile.TemporaryDirectory() as td:
            src, dst = Path(td) / "c2runtime.js", Path(td) / "out.js"
            src.write_text(script, encoding="utf-8")
            ok, msg = closure_compile(install, src, dst, advanced=obfuscate)
            if ok:
                write_text(out / "c2runtime.js", dst.read_text(encoding="utf-8"), bom=True)
            else:
                res.warnings.append("Minify failed; the unminified script was exported. " + msg)

    title = title_of(proj)
    pm = build.data["project"]
    css, js = dependency_tags([d.name for d in deps])
    tpl = ex / "templates" / ("export-fs.html" if is_fullscreen(build) else "export.html")
    write_text(out / "index.html", fill(read_text(tpl), {
        "title": title, "width": str(pm[10]), "height": str(pm[11]), "cssdependencies": css,
        "dependencies": js, "tagline": ""}), bom=True)
    w.append("index.html")
    write_text(out / "appmanifest.json", json.dumps(app_manifest(title, pm, out), indent="\t"), bom=True)
    w.append("appmanifest.json")
    files = ["data.js", "c2runtime.js", JQUERY, "offlineClient.js"] + \
        sorted(f for f in set(w) if f not in ("data.js", "c2runtime.js", JQUERY, "offlineClient.js", "index.html",
                                              "sw.js", "appmanifest.json"))
    write_text(out / "offline.js", json.dumps({"version": int(time.time()), "fileList": files}, indent="\t"), bom=True)
    w.append("offline.js")
    step("Done")
    return res


def app_manifest(title: str, pm: list, out: Path) -> dict:
    orient = {0: "any", 1: "portrait", 2: "landscape"}.get(pm[20], "any")
    icons = [{"src": f"icon-{s}.png", "sizes": f"{s}x{s}", "type": "image/png"}
             for s in (16, 32, 128, 256) if (out / f"icon-{s}.png").is_file()]
    return {"name": title, "short_name": title, "start_url": "index.html",
            "display": "fullscreen" if pm[12] else "browser", "orientation": orient, "icons": icons}
