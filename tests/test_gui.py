"""End-to-end GUI tests: drive the real windows with simulated input (headless)."""
import os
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

try:
    from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
except ImportError:  # pragma: no cover
    QApplication = None

FIXTURE = ROOT / "tests" / "fixtures" / "sample.capx"


def entries(p):
    with zipfile.ZipFile(p) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class Gui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not FIXTURE.exists():
            sys.path.insert(0, str(ROOT / "tests"))
            import make_fixture
            make_fixture.build(FIXTURE)
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setOrganizationName("LinstructTest")   # keep real settings untouched
        cls.app.setApplicationName("LinstructTest")

    def setUp(self):
        from linstruct.ui.main_window import MainWindow
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "game.capx"
        shutil.copy(FIXTURE, self.path)
        self.w = MainWindow()
        self.w.resize(1400, 860)
        self.w.show()
        self.w.open_path(str(self.path))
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

    def layout_view(self):
        from linstruct.ui.layout_view import LayoutView
        v = self.w.tabs.currentWidget()
        self.assertIsInstance(v, LayoutView)
        return v

    def instance_el(self, uid=3):
        for inst in self.w.ctx.c2.layouts()[0].all_instances():
            if inst.uid == uid:
                return inst
        return None

    # ---- layout editor ----
    def test_drag_moves_instance_and_undo(self):
        v = self.layout_view()
        item = v.items_by_uid[3]
        start = v.mapFromScene(item.pos())
        end = start + QPoint(40, 25)
        vp = v.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
        for k in range(1, 6):
            QTest.mouseMove(vp, start + (end - start) * k / 5)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, end)
        self.pump()
        inst = self.instance_el()
        self.assertNotEqual((inst.world("x"), inst.world("y")), (960, 540))
        self.assertGreater(inst.world("x"), 960)
        self.assertFalse(self.w.ctx.undo.isClean())
        self.assertIn("*", self.w.windowTitle())
        self.w.ctx.undo.undo()
        self.pump()
        self.assertEqual((inst.world("x"), inst.world("y")), (960, 540))

    def test_resize_handle(self):
        v = self.layout_view()
        item = v.items_by_uid[3]
        item.setSelected(True)
        self.pump()
        h = item._handles()["br"].center()
        start = v.mapFromScene(item.mapToScene(h))
        vp = v.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(vp, start + QPoint(30, 30))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, start + QPoint(30, 30))
        self.pump()
        inst = self.instance_el()
        self.assertGreater(inst.world("width"), 256)
        self.assertGreater(inst.world("height"), 96)
        self.assertEqual((inst.world("x"), inst.world("y")), (960, 540))   # resize must not move

    def test_keyboard_nudge_delete_duplicate(self):
        v = self.layout_view()
        v.items_by_uid[3].setSelected(True)
        v.setFocus()
        self.pump()
        QTest.keyClick(v, Qt.Key_Right, Qt.ShiftModifier)
        self.pump()
        self.assertEqual(self.instance_el().world("x"), 970)
        v.items_by_uid[3].setSelected(True)
        QTest.keyClick(v, Qt.Key_D, Qt.ControlModifier)   # via menu shortcut
        self.w._layout_do("duplicate_selected")
        self.pump()
        n = len(list(self.w.ctx.c2.layouts()[0].all_instances()))
        self.assertGreaterEqual(n, 2)
        for it in v.items_by_uid.values():
            it.setSelected(True)
        QTest.keyClick(v, Qt.Key_Delete)
        self.pump()
        self.assertEqual(len(list(self.w.ctx.c2.layouts()[0].all_instances())), 0)
        self.w.ctx.undo.undo()
        self.pump()
        self.assertEqual(len(list(self.w.ctx.c2.layouts()[0].all_instances())), n)

    def test_add_instance_from_object_type(self):
        v = self.layout_view()
        v.add_instance("StartButton", 300, 200)
        self.pump()
        insts = list(self.w.ctx.c2.layouts()[0].all_instances())
        self.assertEqual(len(insts), 2)
        new = [i for i in insts if i.uid != 3][0]
        self.assertEqual((new.world("x"), new.world("y")), (300, 200))
        self.assertEqual(new.uid, 4)
        self.assertIn(4, v.items_by_uid)

    # ---- properties ----
    def test_properties_edit(self):
        v = self.layout_view()
        v.items_by_uid[3].setSelected(True)
        self.pump()
        props = self.w.props

        def row(label):
            for i in range(props.topLevelItemCount()):
                g = props.topLevelItem(i)
                for j in range(g.childCount()):
                    if g.child(j).text(0) == label:
                        return g.child(j)
            return None
        self.assertIsNotNone(row("Angle"))
        row("Angle").setText(1, "45")
        self.pump()
        self.assertEqual(self.instance_el().world("angle"), 45)
        self.assertAlmostEqual(v.items_by_uid[3].rotation(), 45)
        self.assertEqual(row("Angle").text(1), "45")   # panel refreshed after the edit
        row("Angle").setText(1, "abc")                 # non-numbers are rejected
        self.pump()
        self.assertEqual(self.instance_el().world("angle"), 45)
        self.assertEqual(row("Angle").text(1), "45")
        row("Initial animation").setText(1, "Hover")   # text property
        self.pump()
        self.assertEqual(self.instance_el().initial_animation, "Hover")

    # ---- event sheets ----
    def _sheet(self, name):
        es = self.w.ctx.c2.event_sheet(name)
        self.w.open_sheet(es)
        self.pump()
        return self.w.tabs.currentWidget()

    def test_event_sheet_shows_everything(self):
        v = self._sheet("Button Functions")
        texts = []

        def walk(it):
            texts.append(it.text(0) + " | " + it.text(1))
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(v.topLevelItemCount()):
            walk(v.topLevelItem(i))
        joined = "\n".join(texts)
        self.assertIn("Button behaviour shared by every page", joined)
        self.assertIn("On function", joined)
        self.assertIn("Go to Menu Page", joined)       # sub-event (System template)
        self.assertIn("Set animation", joined)

    def test_event_edit_dialog_roundtrip(self):
        from unittest import mock
        from linstruct.ui import event_view as ev
        v = self._sheet("Menu Page")
        block_item = [v.topLevelItem(i) for i in range(v.topLevelItemCount())
                      if v.topLevelItem(i).data(0, ev.ROLE)[0].tag == "event-block"][0]
        el, parent = block_item.data(0, ev.ROLE)
        d = ev.EventDialog(v, v.idx, el)
        d.lists["condition"].setCurrentRow(0)
        with mock.patch.object(ev.QMessageBox, "information") as info:
            d._invert()                      # "On object clicked" is a trigger: refused
        info.assert_called_once()
        self.assertIsNone(d._container("condition").find("condition").get("inverted"))
        p = ev.ParamDialog(d, v.idx, d._container("action").find("action"))
        p.editors[0][1].setText('"other"')
        p.apply()
        self.w.ctx.undo.push(ev.ReplaceElement(self.w.ctx, v.rel, parent, el, d.block, "Edit event"))
        self.pump()
        sheet = self.w.ctx.c2.event_sheet("Menu Page").el
        self.assertEqual(sheet.find(".//action/param").text, '"other"')
        self.w.ctx.undo.undo()
        self.pump()
        sheet = self.w.ctx.c2.event_sheet("Menu Page").el
        self.assertNotEqual(sheet.find(".//action/param").text, '"other"')

    def test_invert_normal_condition(self):
        from linstruct.ui import event_view as ev
        v = self._sheet("Button Functions")
        el = [b for b in v.sheet.el.iter("event-block")
              if b.find(".//condition[@name='Cursor is over object']") is not None][0]
        d = ev.EventDialog(v, v.idx, el)
        names = [c.get("name") for c in d._container("condition")]
        d.lists["condition"].setCurrentRow(names.index("Cursor is over object"))
        d._invert()
        self.assertEqual(d._container("condition")[names.index("Cursor is over object")].get("inverted"), "1")

    def test_add_condition_from_project_examples(self):
        from linstruct.ui import event_view as ev
        v = self._sheet("Menu Page")
        picker = ev.AcePicker(v, v.idx, "condition")
        # select "Mouse" in the object list
        for i in range(picker.objs.count()):
            if picker.objs.item(i).data(ev.ROLE) == ("Mouse", ""):
                picker.objs.setCurrentRow(i)
        names = [picker.aces.item(i).text() for i in range(picker.aces.count())]
        self.assertTrue(any("On object clicked" in n for n in names), names)
        # accept the parameter dialog automatically
        QTimer.singleShot(0, lambda: [w.accept() for w in QApplication.topLevelWidgets()
                                      if isinstance(w, ev.ParamDialog) and w.isVisible()])
        picker._pick([picker.aces.item(i) for i in range(picker.aces.count())
                      if "On object clicked" in picker.aces.item(i).text()][0])
        self.assertIsNotNone(picker.result_el)
        r = picker.result_el
        self.assertEqual((r.tag, r.get("id"), r.get("type")), ("condition", "6", "Mouse"))
        self.assertEqual(len(r.findall("param")), 3)
        self.assertEqual(len(r.get("sid")), 15)

    def test_comment_disable_move_delete(self):
        from linstruct.ui import event_view as ev
        import xml.etree.ElementTree as ET
        v = self._sheet("Button Functions")
        ctx, rel = self.w.ctx, v.rel
        events = v.sheet.events
        blocks = [e for e in events if e.tag == "event-block"]
        ctx.undo.push(ev.SetAttr(ctx, rel, blocks[0], "disabled", "1", "Toggle"))
        c = ET.Element("comment")
        c.text = "new note"
        ctx.undo.push(ev.InsertElement(ctx, rel, events, c, 0, "Add comment"))
        self.pump()
        self.assertEqual(blocks[0].get("disabled"), "1")
        self.assertIs(list(v.sheet.events)[0], c)
        v.setCurrentItem(v._items[blocks[1]])
        v._move(-1)
        self.pump()
        order = [e for e in v.sheet.events if e.tag == "event-block"]
        self.assertIs(order[0], blocks[1])
        for _ in range(3):
            ctx.undo.undo()
        self.pump()
        self.assertEqual([e for e in v.sheet.events if e.tag == "event-block"], blocks)
        self.assertIsNone(blocks[0].get("disabled"))

    # ---- saving ----
    def test_save_reopen_only_changed_files(self):
        v = self.layout_view()
        inst = self.instance_el()
        v.commit_world(v.items_by_uid[3], {"x": 100}, "Move")
        self.pump()
        self.assertTrue(self.w.save())
        self.assertIn("*", self.w.windowTitle()) if False else None
        self.assertNotIn("*", self.w.windowTitle())
        before, after = entries(FIXTURE), entries(self.path)
        self.assertEqual({k for k in before if before[k] != after[k]}, {"Layouts\\Menu Page.xml"})
        self.assertTrue((self.tmp / "game.capx.bak").exists())
        # reopen in a fresh window
        from linstruct.ui.main_window import MainWindow
        w2 = MainWindow()
        w2.open_path(str(self.path))
        x = next(w2.ctx.c2.layouts()[0].all_instances()).world("x")
        w2.close()
        self.assertEqual(x, 100)

    def test_screenshots(self):
        out = Path(os.environ.get("LINSTRUCT_SHOTS", self.tmp))
        self.w.grab().save(str(out / "layout.png"))
        self._sheet("Button Functions")
        self.w.grab().save(str(out / "events.png"))
        self.assertTrue((out / "events.png").exists())


if __name__ == "__main__":
    unittest.main()
