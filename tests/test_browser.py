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
sys.path.insert(0, str(ROOT / "tests"))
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
if os.environ.get("LINSTRUCT_JAVA"):          # a java not on PATH, e.g. an unpacked JRE
    os.environ["PATH"] = str(Path(os.environ["LINSTRUCT_JAVA"]).parent) + os.pathsep + os.environ["PATH"]
JAVA = shutil.which("java")
STATE = """(() => { try { const r = cr_getC2Runtime(); const L = r.running_layout; return {
    layout: L && L.name, ticks: r.tickcount,
    types: Object.fromEntries(r.types_by_index.filter(t => !t.is_family).map(t => [t.name, t.instances.length])),
    vars: r.types_by_index.filter(t => !t.is_family).map(t => t.instances.map(i => i.instance_vars)),
    shader: r.glwrap ? r.glwrap.getShaderIndex("glowtest") : -2,
    layout_fx: L.effect_params, layer_fx: L.layers.map(l => l.effect_params),
    inst_fx: r.types_by_index.filter(t => !t.is_family).map(t => t.instances.map(i => i.effect_params)) };
  } catch (e) { return "ERR " + e; } })()"""

# A tiny test shader of our own (Construct 2's effects/ folder isn't needed).
TEST_FX = """varying mediump vec2 vTex;
uniform lowp sampler2D samplerFront;
uniform lowp float intensity;
uniform mediump float radius;
void main(void)
{
    lowp vec4 front = texture2D(samplerFront, vTex);
    gl_FragColor = vec4(front.rgb * (1.0 - intensity * 0.5) + radius * 0.0, front.a);
}
"""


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
        from test_edit import GLOW_XML
        cls.tmp = Path(tempfile.mkdtemp())
        shutil.copy(EX8, cls.tmp / "e.capx")
        # the user's install plus our test effect
        cls.install = inst = cls.tmp / "install"
        inst.mkdir()
        for p in C2.iterdir():
            if p.name != "effects":
                (inst / p.name).symlink_to(p.resolve())
        (inst / "effects").mkdir()
        (inst / "effects" / "glowtest.xml").write_text(GLOW_XML)
        (inst / "effects" / "glowtest.fx").write_text(TEST_FX)
        cls.cat = cat = Catalog.load(str(inst))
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
                   lambda: E.rename_object(c2, cat, "Player", "Hero"),
                   lambda: E.add_effect(c2, cat, "Enemy", "glowtest"),
                   lambda: E.set_effect_param(c2, cat, "Enemy", "Glowtest", "intensity", 0.75, cls._uid(c2, "Enemy")),
                   lambda: E.add_effect(c2, cat, ("layer", "Layout 1", c2.layout("Layout 1").layers()[0].name),
                                        "glowtest"),
                   lambda: E.set_effect_param(c2, cat, ("layer", "Layout 1", c2.layout("Layout 1").layers()[0].name),
                                              "Glowtest", "radius", 5),
                   lambda: E.add_effect(c2, cat, ("layout", "Layout 1"), "glowtest")):
            st = proj.begin_edit()
            fn()
            proj.end_edit(st)
        proj.save()
        cls.proj = Project.open(cls.tmp / "e.capx")

    @staticmethod
    def _uid(c2, type_name):
        return next(i.uid for i in c2.layout("Layout 1").all_instances() if i.type == type_name)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def probe(self, url: str, expr: str = STATE, shot: str | None = None):
        prof = tempfile.mkdtemp()
        env = {**os.environ, "PROFILE_DIR": prof}
        if shot:
            env["SHOT"] = shot
        try:
            r = subprocess.run([NODE, str(ROOT / "tests" / "browser_probe.mjs"), CHROME, url, "6000", expr],
                               capture_output=True, text=True, timeout=120, env=env)
        finally:
            shutil.rmtree(prof, ignore_errors=True)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [])
        if expr is STATE:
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
        # effects reached the runtime: the shader compiled, parameters as set (percent as 0-1)
        self.assertGreaterEqual(st["shader"], 0)
        self.assertEqual(st["layout_fx"], [[0.25, 3]])
        self.assertEqual(st["layer_fx"][0], [[0.25, 5]])
        self.assertIn(sorted([[[0.75, 3]], [[0.25, 3]]]), [sorted(x) for x in st["inst_fx"] if len(x) == 2])

    def test_preview(self):
        from linstruct.build.preview import PreviewServer
        srv = PreviewServer()
        try:
            url = srv.publish(self.proj, str(self.install), "Layout 1", False, catalog=self.cat)
            self.check(self.probe(url), renamed=False)
        finally:
            srv.close()

    def export_and_probe(self, name: str, expr: str = STATE, proj=None, shot=None, **kw):
        from linstruct.build.export import export_html5
        out = self.tmp / name
        res = export_html5(proj or self.proj, str(self.install), out, catalog=self.cat, **kw)
        self.assertEqual([w for w in res.warnings if "inify" in w], [])      # minify didn't fail
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(out)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            return self.probe(f"http://127.0.0.1:{httpd.server_port}/index.html", expr, shot)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_export(self):
        self.check(self.export_and_probe("web"), renamed=True)

    def test_sprite_sheets_look_the_same(self):
        """Frames packed into sprite sheets must draw exactly like separate images (no bleeding)."""
        from linstruct.model import edit as E
        from linstruct.model.c2 import C2Project
        from linstruct.model.project import Project
        from PySide6.QtGui import QImage
        shutil.copy(EX8, self.tmp / "s.capx")
        proj = Project.open(self.tmp / "s.capx")
        c2 = C2Project(proj)
        colours = [(230, 40, 40, 255), (40, 200, 60, 255), (40, 80, 230, 255), (240, 220, 30, 255)]

        def setup():
            E.insert_object(c2, self.cat, "Sprite", "Tiles", image=E.placeholder_png(20, 14, colours[0]))
            for c in colours[1:]:
                E.add_frame(c2, "Tiles", "Default", E.placeholder_png(20, 14, c))
            E.set_animation_attr(c2, "Tiles", "Default", "speed", "0")
            for i in range(4):
                uid = E.place_instance(c2, self.cat, "Layout 1", None, "Tiles", 80 + i * 130, 300)
                inst = next(x for x in c2.layout("Layout 1").all_instances() if x.uid == uid)
                inst.el.find("properties").find("initial-frame").text = str(i)
                w = inst.el.find("world")
                w.find("width").text, w.find("height").text = "120", "84"      # scaled up 6x
        st = proj.begin_edit()
        setup()
        proj.end_edit(st)
        expr = "(() => cr_getC2Runtime().types_by_index.filter(t => t.animations)" \
               ".map(t => t.animations[0].frames.filter(f => f.spritesheeted).length))()"
        a, b = str(self.tmp / "plain.png"), str(self.tmp / "sheets.png")
        sheeted_plain = self.export_and_probe("plain", expr, proj=proj, shot=a, spritesheets=False)
        sheeted = self.export_and_probe("sheets", expr, proj=proj, shot=b, spritesheets=True)
        self.assertEqual(max(sheeted_plain), 0)
        self.assertIn(4, sheeted)                                  # Tiles' 4 frames come from one sheet
        self.assertTrue(any(n.endswith("-sheet0.png") for n in os.listdir(self.tmp / "sheets" / "images")))
        ia = QImage(a).convertToFormat(QImage.Format_RGB32)
        ib = QImage(b).convertToFormat(QImage.Format_RGB32)
        pa, pb = bytes(ia.constBits()), bytes(ib.constBits())
        self.assertEqual(len(pa), len(pb))
        diff = sum(1 for i in range(0, len(pa), 4) if max(abs(pa[i + k] - pb[i + k]) for k in range(3)) > 8)
        if diff >= 20 and os.environ.get("LINSTRUCT_KEEP_SHOTS"):
            shutil.copy(a, os.environ["LINSTRUCT_KEEP_SHOTS"] + "/plain.png")
            shutil.copy(b, os.environ["LINSTRUCT_KEEP_SHOTS"] + "/sheets.png")
        self.assertLess(diff, 20, f"{diff} pixels differ")

    @unittest.skipUnless(JAVA, "needs java (or $LINSTRUCT_JAVA) for the Closure Compiler")
    def test_export_minified(self):
        self.check(self.export_and_probe("web-min", minify=True), renamed=True)

    @unittest.skipUnless(JAVA, "needs java (or $LINSTRUCT_JAVA) for the Closure Compiler")
    def test_export_obfuscated(self):
        # property names are renamed, so only check that it starts and runs without errors
        expr = """(() => { const r = typeof cr_getC2Runtime === "function" && cr_getC2Runtime();
                   return !!r && document.getElementById("c2canvas").width > 0; })()"""
        self.assertTrue(self.export_and_probe("web-obf", expr, minify=True, obfuscate=True))


if __name__ == "__main__":
    unittest.main()
