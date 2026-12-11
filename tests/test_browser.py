"""Run a preview and an HTML5 export of an edited project in a real (headless) Chromium.

Optional: needs a Construct 2 install in c2-reference/ (or $LINSTRUCT_C2), Node.js and a Chromium
($LINSTRUCT_CHROME, or Playwright's headless shell in ~/.cache/ms-playwright). Skipped otherwise."""
import functools
import glob
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))

C2 = Path(os.environ.get("LINSTRUCT_C2", ROOT / "c2-reference"))
EX8 = C2 / "examples" / "8 direction 1 (simple movement).capx"


def find_chrome() -> str | None:
    if os.environ.get("LINSTRUCT_CHROME"):
        return os.environ["LINSTRUCT_CHROME"]
    c = sorted(glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell")))
    return c[-1] if c else shutil.which("chromium") or shutil.which("google-chrome")


CHROME, NODE = find_chrome(), shutil.which("node")
STATE = """(() => { try { const r = cr_getC2Runtime(); return {
    layout: r.running_layout && r.running_layout.name, ticks: r.tickcount,
    types: Object.fromEntries(r.types_by_index.filter(t => !t.is_family).map(t => [t.name, t.instances.length])),
    vars: r.types_by_index.filter(t => !t.is_family).map(t => t.instances.map(i => i.instance_vars)) };
  } catch (e) { return "ERR " + e; } })()"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipUnless(CHROME and NODE and EX8.is_file(), "needs Chromium, Node.js and a Construct 2 install")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from linstruct.model import edit as E
        from linstruct.model.aces import Catalog
        from linstruct.model.c2 import C2Project
        from linstruct.model.project import Project
        cls.tmp = Path(tempfile.mkdtemp())
        shutil.copy(EX8, cls.tmp / "e.capx")
        cls.cat = cat = Catalog.load(str(C2))
        proj = Project.open(cls.tmp / "e.capx")
        c2 = C2Project(proj)
        for fn in (lambda: E.insert_object(c2, cat, "Sprite", "Enemy", image=E.placeholder_png(48, 48)),
                   lambda: E.add_instance_variable(c2, "Enemy", "hp", "number", "3"),
                   lambda: E.place_instance(c2, cat, "Layout 1", None, "Enemy", 200, 150),
                   lambda: E.add_behavior(c2, cat, "Enemy", "Rotate"),
                   lambda: E.insert_object(c2, cat, "Text", "Label"),
                   lambda: E.set_container(c2, "Enemy", ["Label"]),
                   lambda: E.place_instance(c2, cat, "Layout 1", None, "Enemy", 400, 300),
                   lambda: E.new_family(c2, cat, "Things", ["Player", "Enemy"]),
                   lambda: E.add_behavior(c2, cat, "Things", "Sin"),
                   lambda: E.rename_object(c2, cat, "Player", "Hero")):
            st = proj.begin_edit()
            fn()
            proj.end_edit(st)
        proj.save()
        cls.proj = Project.open(cls.tmp / "e.capx")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def probe(self, url: str) -> dict:
        prof = tempfile.mkdtemp()
        try:
            r = subprocess.run([NODE, str(ROOT / "tests" / "browser_probe.mjs"), CHROME, url, "6000", STATE],
                               capture_output=True, text=True, timeout=120, env={**os.environ, "PROFILE_DIR": prof})
        finally:
            shutil.rmtree(prof, ignore_errors=True)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [])
        self.assertIsInstance(out["value"], dict, out["value"])
        return out["value"]

    def check(self, st: dict, renamed: bool) -> None:
        self.assertEqual(st["layout"], "Layout 1")
        self.assertGreater(st["ticks"], 5)
        counts = sorted(st["types"].values())
        self.assertIn(2, counts)                      # two Enemies (and two Labels: the container)
        if not renamed:
            self.assertEqual(st["types"]["Enemy"], 2)
            self.assertEqual(st["types"]["Label"], 2)
            self.assertEqual(st["types"]["Hero"], 1)
        self.assertIn([[3], [3]], st["vars"])          # hp = 3 on both Enemies

    def test_preview(self):
        from linstruct.build.preview import PreviewServer
        srv = PreviewServer()
        try:
            url = srv.publish(self.proj, str(C2), "Layout 1", False, catalog=self.cat)
            self.check(self.probe(url), renamed=False)
        finally:
            srv.close()

    def test_export(self):
        from linstruct.build.export import export_html5
        out = self.tmp / "web"
        export_html5(self.proj, str(C2), out, catalog=self.cat)
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(out)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            self.check(self.probe(f"http://127.0.0.1:{httpd.server_port}/index.html"), renamed=True)
        finally:
            httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
