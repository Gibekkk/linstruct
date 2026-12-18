"""Importing Construct 2's files into Linstruct's data folder (linstruct.c2import)."""
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))

from linstruct import c2import  # noqa: E402

C2 = Path(os.environ.get("LINSTRUCT_C2", ROOT / "c2-reference"))


def fake_install(root: Path) -> Path:
    """A tiny stand-in for a Construct 2 folder (no Scirra files)."""
    files = {
        "exporters/html5/preview.js": "// runtime",
        "exporters/html5/plugins/sprite/edittime.js": "// sprite",
        "exporters/html5/plugins/sprite/runtime.js": "// sprite runtime",
        "exporters/html5/templates/export.html": "<html></html>",
        "exporters/html5/html5.exporter.dll": "MZ",                 # Windows-only: not copied
        "languages/en-US.xml": "<c2language/>",
        "languages/fr-FR.xml": "<c2language/>",                     # unused language: not copied
        "effects/glow.xml": "<c2effect/>",
        "effects/glow.fx": "void main(){}",
        "Construct2.exe": "MZ",                                     # the editor: not copied
        "examples/a.capx": "PK",                                    # not needed
    }
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


class Import(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "data")})
        self.env.start()
        os.environ.pop(c2import.ENV_IMPORT, None)

    def tearDown(self):
        self.env.stop()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def copied(self) -> set[str]:
        d = c2import.data_dir()
        return {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()}

    def test_folder_import_copies_only_what_is_used(self):
        src = fake_install(self.tmp / "Construct 2")
        self.assertIsNone(c2import.imported_dir())
        meta = c2import.import_from(src)
        self.assertEqual(meta["files"], 7)
        self.assertEqual(self.copied(), {
            "exporters/html5/preview.js", "exporters/html5/plugins/sprite/edittime.js",
            "exporters/html5/plugins/sprite/runtime.js", "exporters/html5/templates/export.html",
            "languages/en-US.xml", "effects/glow.xml", "effects/glow.fx", c2import.MARKER})
        self.assertEqual(c2import.imported_dir(), c2import.data_dir())
        self.assertEqual(c2import.info()["source"], str(src))
        # importing again replaces the copy; removing deletes it
        (src / "exporters/html5/plugins/sprite/edittime.js").unlink()
        c2import.import_from(src)
        self.assertNotIn("exporters/html5/plugins/sprite/edittime.js", self.copied())
        c2import.remove()
        self.assertIsNone(c2import.imported_dir())

    def test_zip_import_finds_the_install_and_ignores_unsafe_paths(self):
        src = fake_install(self.tmp / "src" / "Construct 2")
        zp = self.tmp / "c2.zip"
        with zipfile.ZipFile(zp, "w") as z:
            for p in src.rglob("*"):
                if p.is_file():
                    z.write(p, "backup/" + p.relative_to(src.parent).as_posix())
            z.writestr("backup/Construct 2/exporters/html5/../../../../evil.js", "x")
        c2import.import_from(zp)
        self.assertIn("exporters/html5/plugins/sprite/runtime.js", self.copied())
        self.assertFalse((self.tmp / "evil.js").exists())
        self.assertFalse(any("evil" in f for f in self.copied()))

    def test_bad_sources(self):
        with self.assertRaises(c2import.ImportError_):
            c2import.import_from(self.tmp / "nope")
        (self.tmp / "empty").mkdir()
        with self.assertRaises(c2import.ImportError_):
            c2import.import_from(self.tmp / "empty")
        zp = self.tmp / "x.zip"
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr("readme.txt", "hi")
        with self.assertRaises(c2import.ImportError_):
            c2import.import_from(zp)
        # a failed import keeps the earlier copy
        c2import.import_from(fake_install(self.tmp / "ok"))
        with self.assertRaises(c2import.ImportError_):
            c2import.import_from(zp)
        self.assertIsNotNone(c2import.imported_dir())

    def test_declared_import_syncs_and_falls_back(self):
        src = fake_install(self.tmp / "Construct 2")
        self.assertEqual(c2import.sync_declared(), ("", ""))                  # nothing declared
        with mock.patch.dict(os.environ, {c2import.ENV_IMPORT: str(src)}):
            self.assertEqual(c2import.sync_declared()[0], "imported")
            self.assertEqual(c2import.sync_declared()[0], "")                # unchanged: no copy
            time.sleep(1.1)
            (src / "effects/new.fx").write_text("void main(){}")
            self.assertEqual(c2import.sync_declared()[0], "imported")        # source changed
            self.assertIn("effects/new.fx", self.copied())
        with mock.patch.dict(os.environ, {c2import.ENV_IMPORT: str(self.tmp / "gone")}):
            self.assertEqual(c2import.sync_declared()[0], "missing")          # keeps the copy
            self.assertIsNotNone(c2import.imported_dir())

    def test_folder_order(self):
        from linstruct.ui import folders

        class S(dict):
            def value(self, k, d=None):
                return self.get(k, d)
        src = fake_install(self.tmp / "Construct 2")
        other = fake_install(self.tmp / "Other")
        s = S()
        with mock.patch.object(folders, "guess_c2_install", return_value=""):
            self.assertEqual(folders.c2_install(s), "")
            c2import.import_from(src)
            self.assertEqual(folders.c2_install(s), str(c2import.data_dir()))  # the imported copy
            s["c2_install"] = str(other)
            self.assertEqual(folders.c2_install(s), str(other))                # Preferences
            with mock.patch.dict(os.environ, {folders.ENV_C2: str(src)}):
                self.assertEqual(folders.c2_install(s), str(src))              # Nix c2Install
            with mock.patch.dict(os.environ, {folders.ENV_C2: str(self.tmp / "gone")}):
                self.assertEqual(folders.c2_install(s), str(other))            # missing: fall back

    def test_guesses_are_generic(self):
        from linstruct.ui import folders
        home = str(Path.home())
        for c in folders.guess_candidates():
            self.assertFalse("game-archives" in str(c) or "Documents/Projects" in str(c), c)
        self.assertTrue(all(str(c).startswith((home, "/opt")) for c in folders.guess_candidates()))

    @unittest.skipUnless((C2 / "exporters" / "html5" / "preview.js").is_file(), "no Construct 2 install")
    def test_real_install(self):
        from linstruct.model.aces import Catalog
        meta = c2import.import_from(C2)
        d = c2import.data_dir()
        self.assertFalse(list(d.rglob("*.dll")))
        self.assertEqual(sorted(Catalog.load(str(d)).plugins), sorted(Catalog.load(str(C2)).plugins))
        self.assertLess(meta["bytes"], 40 * 1024 * 1024)

    def test_command_line(self):
        src = fake_install(self.tmp / "Construct 2")
        self.assertEqual(c2import.main([str(src)]), 0)
        self.assertEqual(c2import.main([str(self.tmp / "nope")]), 1)
        self.assertEqual(c2import.main([]), 2)


if __name__ == "__main__":
    unittest.main()
