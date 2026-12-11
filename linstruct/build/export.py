"""HTML5 export (Construct 2's "Web (HTML5)" option)."""
from __future__ import annotations

from pathlib import Path

from ..model.aces import Catalog
from ..model.project import Project
from .html5 import BuildError, Html5Build, build_export, find_java


def export_html5(proj: Project, install: str, out_dir: str | Path, *, minify: bool = False, obfuscate: bool = False,
                 spritesheets: bool = True, catalog: Catalog | None = None, progress=None) -> Html5Build:
    return build_export(proj, catalog or Catalog.load(install), install, Path(out_dir), minify=minify,
                        obfuscate=obfuscate, spritesheets=spritesheets, progress=progress)


__all__ = ["export_html5", "BuildError", "find_java"]
