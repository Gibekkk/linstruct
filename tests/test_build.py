"""Preview/export pipeline: expression compiler, runtime script preparation, and (when a Construct 2
install is available in c2-reference/ or $LINSTRUCT_C2) a comparison with Construct 2's own output."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))

from linstruct.build import expr as E  # noqa: E402
from linstruct.build.html5 import export_script  # noqa: E402

C2 = Path(os.environ.get("LINSTRUCT_C2", ROOT / "c2-reference"))
HAVE_C2 = (C2 / "exporters" / "html5" / "preview.js").is_file()
EX8 = C2 / "examples" / "8 direction 1 (simple movement).capx"
# C2's own preview of the example above (saved from its preview server)
GOLDEN8 = C2 / "previews" / "gibekkk-c2-3524IH" / "html5" / "data.js"


class FakeResolver(E.Resolver):
    def system_exp(self, name, nargs=0):
        return {"random": 5, "int": 6, "len": 7}.get(name.lower())

    def event_var(self, name):
        return {"score": "Score"}.get(name.lower())

    def object_type(self, name):
        return {"player": 0}.get(name.lower())

    def instance_var(self, t, name):
        return {"hp": (2, False)}.get(name.lower())

    def behavior(self, t, name):
        return "Platform" if name.lower() == "platform" else None

    def object_exp(self, t, name):
        return {"x": (3, False), "text": (4, True)}.get(name.lower())

    def behavior_exp(self, t, beh, name):
        return (9, False)


class ExpressionTests(unittest.TestCase):
    def parse(self, s):
        return E.Parser(s, FakeResolver()).parse()

    def test_literals_and_precedence(self):
        self.assertEqual(self.parse("1"), [0, 1])
        self.assertEqual(self.parse("1.5"), [1, 1.5])
        self.assertEqual(self.parse('"a"'), [2, "a"])
        self.assertEqual(self.parse("Score + 2 * 3")[0], 4)
        self.assertEqual(self.parse("Score + 2 * 3")[2][0], 6)

    def test_left_associative(self):
        e = self.parse("Score - 1 - 2")
        self.assertEqual(e[0], 5)
        self.assertEqual(e[1][0], 5)          # (Score - 1) - 2

    def test_canonical_variable_name(self):
        self.assertEqual(self.parse("score"), [23, "Score"])

    def test_digit_leading_identifier(self):
        self.assertEqual([(t.kind, t.text) for t in E.tokenize("9patch.X+1e3")][:4],
                         [("id", "9patch"), ("op", "."), ("id", "X"), ("op", "+")])


class ScriptPrepTests(unittest.TestCase):
    def test_strips_preview_only_comments_and_debug_calls(self):
        src = ('﻿// header\n"use strict";\nvar a = "// not a comment"; /* gone */\n'
               'assert2(a, "msg (with parens)");\n/**PREVIEWONLY**/var p = 1;\n'
               '/**BEGIN-PREVIEWONLY**/\nvar q = 2;\n/**END-PREVIEWONLY**/\n'
               'var r = /ab+c\\/d/g.test(a) ? 1 : x / 2;\nobj.log("kept"); log("gone");\n'
               'var s = "{{{splash-c2logo-128}}}";\n')
        out = export_script(src)
        self.assertNotIn("assert2", out)
        self.assertNotIn("var p", out)
        self.assertNotIn("var q", out)
        self.assertNotIn("gone", out)
        self.assertNotIn("header", out)
        self.assertIn('var a = "// not a comment";', out)
        self.assertIn("/ab+c\\/d/g.test(a)", out)
        self.assertIn('obj.log("kept")', out)
        self.assertIn('var s = "";', out)


@unittest.skipUnless(HAVE_C2 and EX8.is_file() and GOLDEN8.is_file(), "no Construct 2 reference install")
class Construct2ComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from linstruct.model.aces import Catalog
        cls.cat = Catalog.load(str(C2))

    def test_preview_data_matches_construct2(self):
        from linstruct.build.compiler import Compiler
        from linstruct.model.project import Project
        ours = Compiler(Project.open(str(EX8)), self.cat).compile().data["project"]
        ref = json.loads(GOLDEN8.read_text(encoding="utf-8-sig"))["project"]
        diffs = []

        def cmp(a, r, path):
            if isinstance(a, list) and isinstance(r, list):
                if len(a) != len(r):
                    diffs.append(path)
                for i, (x, y) in enumerate(zip(a, r)):
                    cmp(x, y, path + (i,))
            elif isinstance(a, float) or isinstance(r, float):
                if abs(a - r) > 1e-4:
                    diffs.append(path)
            elif a != r:
                diffs.append(path)
        cmp(ours, ref, ())
        # the example predates SIDs on some items; Construct 2 invents random ones there
        big = [d for d in diffs if not (isinstance(self._at(ref, d), int) and self._at(ref, d) > 10**13)]
        self.assertEqual(big, [])

    @staticmethod
    def _at(x, path):
        for i in path:
            x = x[i]
        return x

    def test_preview_and_export_folders(self):
        from linstruct.build.html5 import build_export, build_preview
        from linstruct.model.project import Project
        proj = Project.open(str(EX8))
        with tempfile.TemporaryDirectory() as td:
            pv = build_preview(proj, self.cat, str(C2), Path(td) / "pv", debug=True)
            for f in ("preview.html", "debug.html", "data.js", "objrefs.js", "Sprite_plugin.js",
                      "EightDir_behavior.js", "debugger.js", "player-default-000.png"):
                self.assertTrue((pv.out / f).is_file(), f)
            html = (pv.out / "preview.html").read_text(encoding="utf-8-sig")
            self.assertNotIn("{plugin-scripts}", html)
            self.assertIn('<script src="EightDir_behavior.js"></script>', html)
            ex = build_export(proj, self.cat, str(C2), Path(td) / "ex")
            for f in ("index.html", "c2runtime.js", "data.js", "jquery-3.4.1.min.js", "offline.js",
                      "appmanifest.json", "sw.js", "icon-256.png"):
                self.assertTrue((ex.out / f).is_file(), f)
            self.assertTrue(any((ex.out / "images").iterdir()))
            rt = (ex.out / "c2runtime.js").read_text(encoding="utf-8-sig")
            self.assertNotIn("PREVIEWONLY", rt)
            self.assertNotIn("assert2(", rt)
            self.assertIn("cr.getObjectRefTable", rt)
            data = json.loads((ex.out / "data.js").read_text(encoding="utf-8-sig"))["project"]
            self.assertIsNone(data[0])
            self.assertEqual(data[3][0][0], "t0")
            if shutil.which("node"):
                p = subprocess.run(["node", "--check", str(ex.out / "c2runtime.js")], capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
