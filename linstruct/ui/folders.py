"""Where Linstruct looks for things.

Construct 2 folder, first match wins:
  1. $LINSTRUCT_C2_INSTALL (Nix: programs.linstruct.c2Install), if it is a Construct 2 folder;
  2. the folder chosen in Preferences (an import also selects its copy here);
  3. the imported copy in ~/.local/share/linstruct/construct2 (see linstruct.c2import);
  4. a guess: the usual places Construct 2 ends up on Linux (below).
Projects folder (where Open project starts): $LINSTRUCT_PROJECTS_DIR, then Preferences, then the
last folder used, then the home folder.
Export folder (Export project suggests <folder>/<project name>-html5): the folder this project was
last exported to; otherwise $LINSTRUCT_EXPORT_DIR, then Preferences, then the project's own folder.

A folder that is set but doesn't exist is skipped, so Linstruct falls back to the next rule.
Nothing here is specific to one person's machine: the guesses are generic locations only."""
from __future__ import annotations

import glob
import hashlib
import os
from pathlib import Path

from .. import c2import

ENV_C2 = "LINSTRUCT_C2_INSTALL"
ENV_PROJECTS = "LINSTRUCT_PROJECTS_DIR"
ENV_EXPORTS = "LINSTRUCT_EXPORT_DIR"


def is_c2_install(d: str | Path) -> bool:
    return bool(d) and (Path(d) / "exporters" / "html5" / "plugins").is_dir()


def declared(var: str) -> str:
    """The folder named by an environment variable, if it exists ("" otherwise)."""
    v = os.path.expanduser(os.environ.get(var, "").strip())
    return v if v and os.path.isdir(v) else ""


def guess_candidates() -> list[Path]:
    """Generic places a Construct 2 install is found on Linux, in the order tried."""
    home = Path.home()
    pats = [
        # copied over from Windows into the home folder
        home / "Construct 2", home / "Applications" / "Construct 2", home / "Games" / "Construct 2",
        # Wine (default and extra prefixes), Bottles (Flatpak and native), Lutris prefixes
        home / ".wine*" / "drive_c" / "Program Files*" / "Construct 2",
        home / ".var/app/com.usebottles.bottles/data/bottles/bottles/*/drive_c/Program Files*/Construct 2",
        home / ".local/share/bottles/bottles/*/drive_c/Program Files*/Construct 2",
        home / "Games" / "*" / "drive_c" / "Program Files*" / "Construct 2",
        # system-wide copies
        Path("/opt/Construct 2"), Path("/opt/construct2"),
    ]
    out = []
    for p in pats:
        out += sorted(Path(x) for x in glob.glob(str(p)))
    return out


def guess_c2_install() -> str:
    for c in guess_candidates():
        if is_c2_install(c):
            return str(c)
    return ""


def c2_install_locked() -> bool:
    return is_c2_install(declared(ENV_C2))


def imported() -> str:
    d = c2import.imported_dir()
    return str(d) if d is not None and is_c2_install(d) else ""


def c2_install(settings) -> str:
    d = declared(ENV_C2)
    if is_c2_install(d):
        return d
    saved = settings.value("c2_install", "") or ""
    if is_c2_install(saved):
        return saved
    return imported() or guess_c2_install()


def projects_dir_locked() -> bool:
    return bool(declared(ENV_PROJECTS))


def projects_dir(settings) -> str:
    """Start folder for opening projects."""
    for d in (declared(ENV_PROJECTS), settings.value("projects_dir", "") or "", settings.value("last_dir", "") or ""):
        if d and os.path.isdir(d):
            return d
    return str(Path.home())


def export_dir_locked() -> bool:
    return bool(declared(ENV_EXPORTS))


def exports_dir(settings, project_path: str) -> str:
    """The folder exports go into (each project in its own <name>-html5 subfolder)."""
    for d in (declared(ENV_EXPORTS), settings.value("exports_dir", "") or ""):
        if d and os.path.isdir(d):
            return d
    return str(Path(project_path).parent)


def _project_key(project_path: str) -> str:
    return "export_target/" + hashlib.sha1(str(Path(project_path).resolve()).encode()).hexdigest()[:16]


def export_target(settings, project_path: str) -> str:
    """Folder the Export dialog suggests for this project: where it was exported last time (if that
    folder's parent still exists), else <export folder>/<project name>-html5."""
    last = settings.value(_project_key(project_path), "") or ""
    if last and os.path.isdir(os.path.dirname(last.rstrip("/")) or "/"):
        return last
    return str(Path(exports_dir(settings, project_path)) / f"{Path(project_path).stem}-html5")


def remember_export_target(settings, project_path: str, out_dir: str) -> None:
    settings.setValue(_project_key(project_path), out_dir)
