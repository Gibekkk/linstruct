"""Import the parts of a Construct 2 install Linstruct uses into Linstruct's own data folder.

Construct 2's runtime, plugins, templates and effects belong to Scirra and can't be shipped with
Linstruct, so Linstruct reads them from the user's own copy of Construct 2.  Importing copies just
those files (about 15 MB) to ~/.local/share/linstruct/construct2, laid out like an install, so
Linstruct keeps working without the original folder (no Wine / Bottles needed afterwards).  The
copy stays on this computer; nothing is redistributed.

Sources: a Construct 2 folder (the one containing exporters/), or a .zip of one.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

MARKER = "linstruct-import.json"
ENV_IMPORT = "LINSTRUCT_C2_IMPORT"
SKIP_SUFFIXES = {".dll", ".exe", ".pdb", ".lib"}      # Windows-only parts of the editor/exporter


class ImportError_(Exception):
    """A source that can't be imported (shown to the user as is)."""


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "linstruct" / "construct2"


def wanted(rel: str) -> bool:
    """Is this path (relative to the install, '/'-separated) one Linstruct uses?"""
    p = PurePosixPath(rel)
    parts = p.parts
    if not parts or any(x in ("..", "") for x in parts) or p.suffix.lower() in SKIP_SUFFIXES:
        return False
    if parts[:2] == ("exporters", "html5") and len(parts) > 2:
        return True
    if parts[0] == "effects" and len(parts) == 2:
        return True
    return parts == ("languages", "en-US.xml")


def is_install(d: str | Path) -> bool:
    return (Path(d) / "exporters" / "html5" / "preview.js").is_file()


def imported_dir() -> Path | None:
    """The imported copy, if there is a usable one."""
    d = data_dir()
    return d if is_install(d) and (d / MARKER).is_file() else None


def info(d: Path | None = None) -> dict:
    d = d or data_dir()
    try:
        return json.loads((d / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---- sources ------------------------------------------------------------------------------------------

def _folder_files(src: Path) -> list[tuple[str, Path]]:
    out = []
    for root, dirs, files in os.walk(src):
        rel_root = Path(root).relative_to(src).as_posix()
        if rel_root == ".":
            dirs[:] = [x for x in dirs if x in ("exporters", "effects", "languages")]
        for f in files:
            rel = f if rel_root == "." else f"{rel_root}/{f}"
            if wanted(rel):
                out.append((rel, Path(root) / f))
    return out


def _zip_prefix(z: zipfile.ZipFile) -> str:
    """The folder inside the zip that holds the install ('' or 'Construct 2/' ...)."""
    best = None
    for n in z.namelist():
        n2 = n.replace("\\", "/")
        if n2.endswith("exporters/html5/preview.js"):
            pre = n2[: -len("exporters/html5/preview.js")]
            if best is None or len(pre) < len(best):
                best = pre
    if best is None:
        raise ImportError_("That .zip doesn't contain a Construct 2 install (no exporters/html5/preview.js).")
    return best


def fingerprint(src: str | Path) -> str:
    """Changes when the source's relevant files change (used to re-import a declared source)."""
    src = Path(src)
    h = hashlib.sha1()
    if src.is_file():
        st = src.stat()
        h.update(f"zip:{st.st_size}:{int(st.st_mtime)}".encode())
    else:
        for rel, p in sorted(_folder_files(src)):
            st = p.stat()
            h.update(f"{rel}:{st.st_size}:{int(st.st_mtime)}\n".encode())
    return h.hexdigest()


def check_source(src: str | Path) -> Path:
    src = Path(os.path.expanduser(str(src)))
    if src.is_file() and zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            _zip_prefix(z)
        return src
    if src.is_dir():
        if not is_install(src):
            raise ImportError_(f"{src} isn't a Construct 2 folder (it has no exporters/html5/preview.js).")
        return src
    raise ImportError_(f"{src} doesn't exist.")


# ---- import ------------------------------------------------------------------------------------------

def import_from(src: str | Path, progress=None, dest: Path | None = None) -> dict:
    """Copy what Linstruct needs from a Construct 2 folder or .zip.  Replaces an earlier import
    only when this one succeeds.  progress(done, total) is called now and then.  -> the info."""
    src = check_source(src)
    dest = dest or data_dir()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".construct2-import-", dir=dest.parent))
    try:
        n = size = 0
        if src.is_file():
            with zipfile.ZipFile(src) as z:
                pre = _zip_prefix(z)
                members = []
                for zi in z.infolist():
                    name = zi.filename.replace("\\", "/")
                    if zi.is_dir() or not name.startswith(pre):
                        continue
                    rel = name[len(pre):]
                    if wanted(rel):
                        members.append((rel, zi))
                for i, (rel, zi) in enumerate(members):
                    out = tmp / rel
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(zi) as fi, open(out, "wb") as fo:
                        shutil.copyfileobj(fi, fo)
                    n, size = n + 1, size + zi.file_size
                    if progress and i % 50 == 0:
                        progress(i, len(members))
        else:
            files = _folder_files(src)
            for i, (rel, p) in enumerate(files):
                out = tmp / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, out)
                n, size = n + 1, size + p.stat().st_size
                if progress and i % 50 == 0:
                    progress(i, len(files))
        if not is_install(tmp):
            raise ImportError_("The import is incomplete (exporters/html5/preview.js is missing).")
        meta = {"source": str(src), "imported": time.strftime("%Y-%m-%d %H:%M"), "files": n, "bytes": size,
                "fingerprint": fingerprint(src)}
        (tmp / MARKER).write_text(json.dumps(meta, indent=1), encoding="utf-8")
        old = None
        if dest.exists():
            old = dest.with_name(dest.name + ".old")
            shutil.rmtree(old, ignore_errors=True)
            dest.rename(old)
        tmp.rename(dest)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
        if progress:
            progress(n, n)
        return meta
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def remove() -> None:
    shutil.rmtree(data_dir(), ignore_errors=True)


def sync_declared() -> tuple[str, str]:
    """$LINSTRUCT_C2_IMPORT (Nix: programs.linstruct.c2ImportFrom): import it when there's no copy
    yet or the source changed.  A missing source is not an error: the existing copy (if any) stays.
    -> (status, message) with status in "", "imported", "missing", "error"."""
    src = os.environ.get(ENV_IMPORT, "").strip()
    if not src:
        return "", ""
    src = os.path.expanduser(src)
    if not os.path.exists(src):
        return "missing", f"Construct 2 source to import not found: {src}"
    try:
        check_source(src)
        cur = info() if imported_dir() else {}
        if cur.get("source") == str(Path(src)) and cur.get("fingerprint") == fingerprint(src):
            return "", ""
        meta = import_from(src)
    except (ImportError_, OSError, zipfile.BadZipFile) as e:
        return "error", f"Importing Construct 2 files failed: {e}"
    return "imported", f"Imported {meta['files']} Construct 2 files from {src}"


def main(argv: list[str]) -> int:
    """linstruct --import-construct2 PATH   (folder or .zip)"""
    if len(argv) < 1:
        print("usage: linstruct --import-construct2 <Construct 2 folder or .zip>")
        return 2
    try:
        meta = import_from(argv[0], progress=None)
    except (ImportError_, OSError, zipfile.BadZipFile) as e:
        print(f"linstruct: {e}")
        return 1
    print(f"Imported {meta['files']} files ({meta['bytes'] // 1024} KB) into {data_dir()}")
    return 0
