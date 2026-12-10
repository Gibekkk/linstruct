"""Stress tests on a richer project (tiled bg, text, behaviors, groups, variables...)."""
import os
import random
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))
sys.path.insert(0, str(ROOT / "tests"))

from linstruct.model import xmlio  # noqa: E402
from linstruct.model.c2 import C2Project  # noqa: E402
from linstruct.model.project import Project  # noqa: E402

RICH = ROOT / "tests" / "fixtures" / "rich.capx"

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


def entries(p):
    with zipfile.ZipFile(p) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def setUpModule():
    if not RICH.exists():
        import make_fixture
        make_fixture.build_rich(RICH)


class RichModel(unittest.TestCase):
    def test_roundtrip_and_style(self):
        p = Project.open(RICH)
        with tempfile.TemporaryDirectory() as d:
            out = p.save(Path(d) / "r.capx")
            self.assertEqual(entries(RICH), entries(out))
        for rel, data in p.files.items():
            if rel.endswith((".xml", ".caproj")):
                nl, bom = xmlio.detect_style(data)
                self.assertEqual(data, xmlio.serialize(xmlio.parse(data), nl, bom), rel)

    def test_model(self):
        c2 = C2Project(Project.open(RICH))
        lay = c2.layout("Level 1")
        self.assertEqual([l.name for l in lay.layers()], ["Background", "Main", "HUD", "Debug"])
        self.assertFalse(lay.layers()[3].visible)
        self.assertEqual(lay.layers()[0].parallax, (0.5, 0.5))
        self.assertEqual(c2.object_type("Ground").texture_path(), "Textures/Ground.png")
        self.assertEqual(c2.object_type("Player").behaviors()[0].get("name"), "Platform")
        self.assertEqual(c2.next_uid(), 14)
        p12 = [i for i in lay.all_instances() if i.uid == 12][0]
        self.assertEqual(p12.world("width"), -96)


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class RichGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setOrganizationName("LinstructTest")
        cls.app.setApplicationName("LinstructTest")

    def setUp(self):
        from linstruct.ui.main_window import MainWindow
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "rich.capx"
        shutil.copy(RICH, self.path)
        self.w = MainWindow()
        self.w.resize(1400, 860)
        self.w.show()
        self.w.open_path(str(self.path))
        self.w.open_layout(self.w.ctx.c2.layout("Level 1"))
        self.pump()

    def tearDown(self):
        self.w.ctx.undo.setClean()
        self.w.close()
        self.w.deleteLater()
        self.pump()
        shutil.rmtree(self.tmp)

    def pump(self, n=3):
        for _ in range(n):
            self.app.processEvents()

    def test_render_and_layers(self):
        v = self.w.current_layout_view()
        self.assertEqual(set(v.items_by_uid), {10, 11, 12, 13})
        self.assertTrue(v.items_by_uid[10].tiled)
        self.assertTrue(v.items_by_uid[12].flip_x)
        self.assertAlmostEqual(v.items_by_uid[12].rotation(), 30)
        self.assertEqual(self.w.layers.count(), 4)
        self.assertEqual(self.w.layers.item(0).text(), "Debug")   # top layer first
        # hide "Main" in the editor only
        from PySide6.QtCore import Qt
        main = [self.w.layers.item(i) for i in range(4) if self.w.layers.item(i).text() == "Main"][0]
        main.setCheckState(Qt.Unchecked)
        self.pump()
        self.assertFalse(v.items_by_uid[11].isVisible())
        self.assertTrue(self.w.ctx.undo.isClean())   # view-only, not an edit
        shots = os.environ.get("LINSTRUCT_SHOTS")
        main.setCheckState(Qt.Checked)
        self.pump()
        if shots:
            self.w.grab().save(str(Path(shots) / "rich_layout.png"))

    def test_add_to_selected_layer(self):
        v = self.w.current_layout_view()
        hud = [self.w.layers.item(i) for i in range(4) if self.w.layers.item(i).text() == "HUD"][0]
        self.w.layers.setCurrentItem(hud)
        v.add_instance("Score", 500, 30)   # Text: copied from the existing instance
        self.pump()
        hud_layer = [l for l in v.layout.layers() if l.name == "HUD"][0]
        self.assertEqual(len(hud_layer.instances()), 2)
        new = hud_layer.instances()[-1]
        self.assertEqual(new.uid, 14)
        self.assertEqual([p.tag for p in new.properties()][0], "text")

    def test_event_sheet_rendering(self):
        es = self.w.ctx.c2.event_sheet("Level")
        self.w.open_sheet(es)
        self.pump()
        v = self.w.tabs.currentWidget()
        texts = []

        def walk(it):
            texts.append(it.text(0) + " | " + it.text(1))
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(v.topLevelItemCount()):
            walk(v.topLevelItem(i))
        j = "\n".join(texts)
        self.assertIn("Global number Score = 0", j)
        self.assertIn('Constant text TITLE = "Level & more"', j)
        self.assertIn("Include event sheet", j)
        self.assertIn("Group: Movement", j)
        self.assertIn("Local number speed = 10", j)
        self.assertIn("— or —", j)
        self.assertIn("✗", j)                       # inverted condition
        self.assertIn("Player: Platform", j)        # behavior action
        self.assertIn("日本語 <ok>", j)
        shots = os.environ.get("LINSTRUCT_SHOTS")
        if shots:
            self.w.grab().save(str(Path(shots) / "rich_events.png"))

    def test_random_edits_then_undo_all_is_identical(self):
        """Hundreds of random edits, then undo everything: saved file == original."""
        rnd = random.Random(1234)
        v = self.w.current_layout_view()
        ctx = self.w.ctx
        from linstruct.ui import event_view as ev
        import xml.etree.ElementTree as ET
        es = ctx.c2.event_sheet("Level")
        for step in range(300):
            op = rnd.choice(["move", "resize", "dup", "del", "add", "prop", "evattr", "comment"])
            uids = list(v.items_by_uid)
            if op in ("move", "resize", "dup", "del", "prop") and not uids:
                op = "add"
            if op == "move":
                it = v.items_by_uid[rnd.choice(uids)]
                v.commit_world(it, {"x": rnd.uniform(-100, 3000), "y": rnd.uniform(0, 1000)}, "Move")
            elif op == "resize":
                it = v.items_by_uid[rnd.choice(uids)]
                v.commit_world(it, {"width": rnd.uniform(5, 400), "angle": rnd.uniform(0, 360)}, "Resize")
            elif op in ("dup", "del"):
                for it in v.items_by_uid.values():
                    it.setSelected(False)
                v.items_by_uid[rnd.choice(uids)].setSelected(True)
                (v.duplicate_selected if op == "dup" else v.delete_selected)()
            elif op == "add":
                v.add_instance(rnd.choice(["Player", "Score", "Ground"]), rnd.uniform(0, 3000), rnd.uniform(0, 1000))
            elif op == "prop":
                inst = v.items_by_uid[rnd.choice(uids)].inst
                props = inst.el.find("properties")
                if props is not None and len(props):
                    tag = rnd.choice(list(props)).tag
                    ctx.undo.push(ev.SetText(ctx, v.layout.rel, props, tag, f"v{step}", "Prop"))
            elif op == "evattr":
                blocks = [e for e in es.el.iter("event-block")]
                b = rnd.choice(blocks)
                ctx.undo.push(ev.SetAttr(ctx, es.rel, b, "disabled", None if b.get("disabled") else "1"))
            elif op == "comment":
                c = ET.Element("comment")
                c.text = f"note {step} <&>"
                ctx.undo.push(ev.InsertElement(ctx, es.rel, es.events, c, rnd.randint(0, len(es.events))))
            self.pump(1)
        self.assertFalse(ctx.undo.isClean())
        while ctx.undo.canUndo():
            ctx.undo.undo()
        self.pump()
        out = self.tmp / "after.capx"
        ctx.proj.save(out)
        self.assertEqual(entries(RICH), entries(out))


if __name__ == "__main__":
    unittest.main()
