"""Where Linstruct looks for things.  Nix users can set folders declaratively (the flake's
Home Manager module sets these environment variables); a folder that isn't set or doesn't
exist falls back to the normal behaviour: Preferences, then a guess / the last folder used."""
from __future__ import annotations

import glob
import os
from pathlib import Path

ENV_C2 = "LINSTRUCT_C2_INSTALL"
ENV_PROJECTS = "LINSTRUCT_PROJECTS_DIR"


def is_c2_install(d: str | Path) -> bool:
    return bool(d) and (Path(d) / "exporters" / "html5" / "plugins").is_dir()


def declared(var: str) -> str:
    """The folder named by an environment variable, if it exists ("" otherwise)."""
    v = os.path.expanduser(os.environ.get(var, "").strip())
    return v if v and os.path.isdir(v) else ""


def guess_c2_install() -> str:
    home = Path.home()
    cands = [home / "Documents/Projects/Construct/game-archives/Construct 2"]
    cands += [Path(p) for p in glob.glob(str(home / ".var/app/com.usebottles.bottles/data/bottles/bottles/*/drive_c/Program Files/Construct 2"))]
    cands += [Path(p) for p in glob.glob(str(home / ".wine*/drive_c/Program Files*/Construct 2"))]
    for c in cands:
        if is_c2_install(c):
            return str(c)
    return ""


def c2_install_locked() -> bool:
    return is_c2_install(declared(ENV_C2))


def c2_install(settings) -> str:
    d = declared(ENV_C2)
    if is_c2_install(d):
        return d
    saved = settings.value("c2_install", "") or ""
    if is_c2_install(saved):
        return saved
    return guess_c2_install()


def projects_dir_locked() -> bool:
    return bool(declared(ENV_PROJECTS))


def projects_dir(settings) -> str:
    """Start folder for opening projects."""
    for d in (declared(ENV_PROJECTS), settings.value("projects_dir", "") or "", settings.value("last_dir", "") or ""):
        if d and os.path.isdir(d):
            return d
    return str(Path.home())
