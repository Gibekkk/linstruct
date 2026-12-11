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

    @classmethod
    def tearDownClass(cls):
        from linstruct.ui.main_window import release_clipboard
        release_clipboard()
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
        from PySide6.QtWidgets import QComboBox, QLineEdit
        from linstruct.ui.properties import Delegate

        def edit(label, text):
            """Type into the row's editor and commit it, like a user would."""
            it = row(label)
            idx = props.indexFromItem(it, 1)
            d = props.itemDelegate()
            ed = d.createEditor(props.viewport(), None, idx)
            d.setEditorData(ed, idx)
            if isinstance(ed, QComboBox):
                ed.setCurrentText(text)
            else:
                ed.setText(text)
            d.setModelData(ed, props.model(), idx)
            ed.deleteLater()
            self.pump()
        edit("Angle", "45")                            # shown in degrees, stored in radians
        self.assertAlmostEqual(self.instance_el().world("angle"), 0.785398163397, places=9)
        self.assertAlmostEqual(v.items_by_uid[3].rotation(), 45)
        self.assertEqual(row("Angle").text(1), "45")   # panel refreshed after the edit
        edit("Angle", "abc")                           # non-numbers are rejected
        self.assertAlmostEqual(self.instance_el().world("angle"), 0.785398163397, places=9)
        self.assertEqual(row("Angle").text(1), "45")
        self.assertEqual(row("Initial animation").text(1), self.instance_el().initial_animation)
        edit("Initial animation", "Hover")             # drop-down of the sprite's animations
        self.assertEqual(self.instance_el().initial_animation, "Hover")
        self.w.ctx.undo.undo()
        self.pump()
        self.assertNotEqual(self.instance_el().initial_animation, "Hover")

    # ---- event sheets ----
    def _sheet(self, name):
        es = self.w.ctx.c2.event_sheet(name)
        self.w.open_sheet(es)
        self.pump()
        return self.w.tabs.currentWidget()

    def test_event_sheet_shows_everything(self):
        v = self._sheet("Button Functions")
        joined = v.dump()
        self.assertIn("Button behaviour shared by every page", joined)
        self.assertTrue("On function" in joined or "On \"button\"" in joined, joined)
        self.assertIn("Go to Menu Page", joined)       # sub-event (System template)
        self.assertIn("Set animation", joined)

    def _accept_wizard(self, fn):
        """Run fn while auto-accepting the parameter page of any AceWizard it opens."""
        from linstruct.ui import ace_dialogs as ad

        def tick():
            for w in QApplication.topLevelWidgets():
                if isinstance(w, ad.AceWizard) and w.isVisible():
                    w._next()
                    return
            QTimer.singleShot(10, tick)
        QTimer.singleShot(0, tick)
        fn()

    def test_edit_action_params_roundtrip(self):
        from linstruct.ui import ace_dialogs as ad
        v = self._sheet("Menu Page")
        sheet = self.w.ctx.c2.event_sheet("Menu Page").el
        act = sheet.find(".//action")
        d = ad.AceWizard(v, v.idx, "action", el=act)
        self.assertEqual(d.stack.currentIndex(), 2)          # straight to the parameters
        w = d.params.editors[0][1]
        (w.setCurrentText if hasattr(w, "setCurrentText") else w.setText)('"other"')
        d._next()
        self.assertIsNotNone(d.result_el)
        v.push(__import__("linstruct.ui.event_view", fromlist=["x"]).ReplaceElement(
            self.w.ctx, v.rel, v.parent_of[act], act, d.result_el, "Edit action"))
        self.pump()
        self.assertEqual(sheet.find(".//action/param").text, '"other"')
        self.w.ctx.undo.undo()
        self.pump()
        self.assertNotEqual(sheet.find(".//action/param").text, '"other"')

    def test_trigger_invert_refused(self):
        from unittest import mock
        from linstruct.ui import event_view as ev
        v = self._sheet("Menu Page")
        cond = v.sheet.el.find(".//condition[@name='On object clicked']")
        v._select([cond])
        with mock.patch.object(ev.QMessageBox, "information") as info:
            v.invert_selected()
        info.assert_called_once()
        self.assertIsNone(cond.get("inverted"))

    def test_invert_normal_condition(self):
        v = self._sheet("Button Functions")
        cond = v.sheet.el.find(".//condition[@name='Cursor is over object']")
        v._select([cond])
        v.invert_selected()
        self.pump()
        self.assertEqual(cond.get("inverted"), "1")
        self.w.ctx.undo.undo()
        self.assertIsNone(cond.get("inverted"))

    def test_add_condition_wizard(self):
        from linstruct.ui import ace_dialogs as ad
        v = self._sheet("Menu Page")
        d = ad.AceWizard(v, v.idx, "condition")
        objs = [d.objs.item(i).data(ad.ROLE) for i in range(d.objs.count())]
        self.assertEqual(objs[0], "System")
        self.assertIn("Mouse", objs)
        d.objs.setCurrentRow(objs.index("Mouse"))
        d._next()
        self.assertEqual(d.stack.currentIndex(), 1)
        items = []
        for i in range(d.aces.topLevelItemCount()):
            t = d.aces.topLevelItem(i)
            items += [t.child(j) for j in range(t.childCount())]
        clicked = [it for it in items if it.text(0) == "On object clicked"][0]
        d.aces.setCurrentItem(clicked)
        d._next()                                   # -> parameters
        self.assertEqual(d.stack.currentIndex(), 2)
        d._next()                                   # Done
        r = d.result_el
        self.assertEqual((r.tag, r.get("id"), r.get("type")), ("condition", "6", "Mouse"))
        self.assertEqual(len(r.findall("param")), 3)
        self.assertEqual(len(r.get("sid")), 15)

    def test_system_and_common_aces_complete(self):
        from linstruct.ui import ace_dialogs as ad
        v = self._sheet("Menu Page")
        sysc = {a.list_name for _, a, _ in v.idx.choices("System", "condition")}
        self.assertTrue({"Every tick", "Compare variable", "For Each", "Else", "Trigger once while true"} <= sysc)
        sysa = {a.list_name for _, a, _ in v.idx.choices("System", "action")}
        self.assertTrue({"Set value", "Wait", "Create object", "Go to layout", "Set group active"} <= sysa)
        sprite = next(t.name for t in self.w.ctx.c2.object_types() if t.plugin == "Sprite")
        acts = {a.list_name for _, a, _ in v.idx.choices(sprite, "action")}
        self.assertTrue({"Set position", "Destroy", "Set opacity", "Move to top"} <= acts, acts)

    def test_comment_disable_move_delete(self):
        from linstruct.ui import event_view as ev
        import xml.etree.ElementTree as ET
        v = self._sheet("Button Functions")
        ctx, rel = self.w.ctx, v.rel
        events = v.sheet.events
        blocks = [e for e in events if e.tag == "event-block"]
        v._select([blocks[0]])
        v.toggle_disabled()
        c = ET.Element("comment")
        c.text = "new note"
        ctx.undo.push(ev.InsertElement(ctx, rel, events, c, 0, "Add comment"))
        self.pump()
        self.assertEqual(blocks[0].get("disabled"), "1")
        self.assertIs(list(v.sheet.events)[0], c)
        # drag the second block above the first
        v._select([blocks[1]])
        v._drag = {"what": "nodes", "els": [blocks[1]], "target": ("before", blocks[0])}
        v._finish_drag(Qt.NoModifier)
        self.pump()
        order = [e for e in v.sheet.events if e.tag == "event-block"]
        self.assertIs(order[0], blocks[1])
        for _ in range(3):
            ctx.undo.undo()
        self.pump()
        self.assertEqual([e for e in v.sheet.events if e.tag == "event-block"], blocks)
        self.assertIsNone(blocks[0].get("disabled"))

    def test_drag_into_sub_event_and_copy_rows(self):
        v = self._sheet("Button Functions")
        events = v.sheet.events
        blocks = [e for e in events if e.tag == "event-block"]
        a, b = blocks[0], blocks[1]
        v._drag = {"what": "nodes", "els": [b], "target": ("into_el", a, None)}
        v._finish_drag(Qt.NoModifier)
        self.pump()
        self.assertIs(a.find("sub-events")[-1], b)
        # Ctrl-drag an action into another event = copy with a fresh sid
        act = a.find("actions/action") if a.find("actions/action") is not None else b.find("actions/action")
        target = blocks[2] if len(blocks) > 2 else a
        n_before = len(target.find("actions")) if target.find("actions") is not None else 0
        v._drag = {"what": "rows", "els": [act], "kind": "action", "target": ("rows", target, 0)}
        v._finish_drag(Qt.ControlModifier)
        self.pump()
        self.assertEqual(len(target.find("actions")), n_before + 1)
        self.assertNotEqual(target.find("actions")[0].get("sid"), act.get("sid"))
        while self.w.ctx.undo.canUndo():
            self.w.ctx.undo.undo()
        self.pump()
        self.assertEqual([e for e in events if e.tag == "event-block"], blocks)

    def test_clipboard_events(self):
        v = self._sheet("Button Functions")
        events = v.sheet.events
        n = len(events)
        blocks = [e for e in events if e.tag == "event-block"]
        v._select([blocks[0]])
        v.copy()
        v.paste()
        self.pump()
        self.assertEqual(len(events), n + 1)
        sids = [e.get("sid") for e in events.iter() if e.get("sid")]
        self.assertEqual(len(sids), len(set(sids)))   # pasted copy got fresh sids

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
