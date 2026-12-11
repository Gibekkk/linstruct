"""GUI for structural editing: ribbon, Projects bar menus, Properties bar editors, dialogs,
undo across tabs, family icons."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))
sys.path.insert(0, str(ROOT / "tests"))

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

RICH = ROOT / "tests" / "fixtures" / "rich.capx"
C2 = Path(os.environ.get("LINSTRUCT_C2", ROOT / "c2-reference"))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class GuiEdit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not RICH.exists():
            import make_fixture
            make_fixture.build_rich(RICH)
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        from linstruct.ui.main_window import release_clipboard
        release_clipboard()

    def setUp(self):
        from linstruct.model.aces import Catalog
        from linstruct.ui import icons
        from linstruct.ui.main_window import MainWindow
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(RICH, self.tmp / "r.capx")
        self.w = MainWindow()
        if (C2 / "exporters" / "html5").is_dir():
            self.w.catalog = self.w.ctx.catalog = Catalog.load(str(C2))
            icons.set_catalog(self.w.catalog)
        self.w.show()
        self.w.open_path(str(self.tmp / "r.capx"))
        self.pump()
        self.c2 = self.w.ctx.c2

    def tearDown(self):
        for d in self.w.actions._dialogs:
            d.close()
        self.w.ctx.undo.setClean()
        self.w.close()
        self.w.deleteLater()
        self.pump()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pump(self, n=4):
        for _ in range(n):
            self.app.processEvents()

    def edit(self, fn, label="test"):
        from linstruct.ui.context import run_edit
        r = run_edit(self.w.ctx, label, fn)
        self.pump()
        return r

    def test_ribbon_has_export_not_a_second_run_project(self):
        texts = [a.text() for a in self.w.ribbon.findChildren(type(self.w.run_act))]
        page_buttons = [b.text() for b in self.w.ribbon.findChildren(__import__("PySide6.QtWidgets", fromlist=["QToolButton"]).QToolButton)]
        self.assertIn("Run layout", page_buttons)
        self.assertNotIn("Run project", page_buttons)
        self.assertTrue(any(t.startswith("&Export project") or t.startswith("Export project") for t in page_buttons + texts))
        self.assertIn("New object", page_buttons)
        self.assertEqual(self.w.run_act.text(), "Run layout")
        self.w.open_sheet(self.c2.event_sheet("Level"))       # label no longer switches
        self.pump()
        self.assertEqual(self.w.run_act.text(), "Run layout")

    def test_family_icon_is_the_member_icon(self):
        from linstruct.ui import icons
        fam = icons.type_pixmap(self.c2, "Buttons", 20).toImage()
        member = icons.type_pixmap(self.c2, "StartButton", 20).toImage()
        self.assertEqual(fam, member)

    def test_every_tree_item_has_a_menu(self):
        stack = [self.w.tree.topLevelItem(0)]
        n = 0
        while stack:
            it = stack.pop()
            m = self.w._tree_menu_for(it)
            if it.data(0, 0x0100) is not None:
                self.assertIsNotNone(m)
                n += 1
            stack.extend(it.child(i) for i in range(it.childCount()))
        self.assertGreater(n, 20)

    def test_insert_rename_undo_keeps_tabs(self):
        from linstruct.model import edit as E
        self.w.open_layout(self.c2.layout("Level 1"))
        self.pump()
        self.edit(lambda: E.insert_object(self.c2, self.w.catalog, "Sprite", "Enemy"))
        self.assertIn("Enemy", [self.w.objects.item(i).text() for i in range(self.w.objects.count())])
        v = self.w.current_layout_view()
        v.add_instance("Enemy", 50, 60)
        self.pump()
        self.assertEqual(sum(1 for i in v.layout.all_instances() if i.type == "Enemy"), 1)
        self.edit(lambda: E.rename_layout(self.c2, self.w.catalog, "Level 1", "Stage"))
        self.assertEqual(self.w.current_layout_view().layout.rel, "Layouts/Stage.xml")
        self.assertIn("Stage", [self.w.tabs.tabText(i) for i in range(self.w.tabs.count())])
        self.w.ctx.undo.undo()
        self.pump()
        self.assertEqual(self.w.current_layout_view().layout.rel, "Layouts/Level 1.xml")
        self.w.ctx.undo.undo()     # the placed instance
        self.w.ctx.undo.undo()     # the new object
        self.pump()
        self.assertIsNone(self.c2.object_type("Enemy"))
        self.w.ctx.undo.redo()
        self.pump()
        self.assertIsNotNone(self.c2.object_type("Enemy"))

    def test_deleting_a_layout_closes_its_tab(self):
        from linstruct.model import edit as E
        self.w.open_layout(self.c2.layout("Level 1"))
        self.pump()
        self.edit(lambda: E.delete_layout(self.c2, self.w.catalog, "Level 1"))
        self.pump()
        self.assertNotIn("Level 1", [self.w.tabs.tabText(i) for i in range(self.w.tabs.count())])

    def test_failed_edit_changes_nothing(self):
        from linstruct.model import edit as E
        from linstruct.ui.context import run_edit
        n = self.w.ctx.undo.count()
        with self.assertRaises(E.EditError):
            run_edit(self.w.ctx, "bad", lambda: E.rename_object(self.c2, None, "Player", "Score"))
        self.assertEqual(self.w.ctx.undo.count(), n)
        self.assertIsNotNone(self.c2.object_type("Player"))

    def test_properties_rows_are_typed(self):
        inst = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Score")
        self.w.props.show_target(inst)
        self.pump()
        rows = {r.label: r for r in self.w.props.rows}
        if self.w.catalog:
            self.assertEqual(rows["Horizontal alignment"].kind, "combo")
            self.assertIn("Center", rows["Horizontal alignment"].options)
            self.assertEqual(rows["Font"].kind, "font")
            self.assertEqual(rows["Color"].kind, "color")
            rows["Horizontal alignment"].commit("Center")
            self.pump()
            inst = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Score")
            self.assertEqual(inst.el.find("properties").find("horizontal-alignment").text, "Center")
        self.assertEqual(rows["Name"].kind, "text")
        rows["Name"].commit("Points")                   # object type rename from the Properties bar
        self.pump()
        self.assertIsNotNone(self.c2.object_type("Points"))
        self.assertTrue(any(r.label == "Name" and r.value == "Points" for r in self.w.props.rows))

    def test_layer_properties(self):
        from linstruct.ui.properties import LayerRef
        self.w.props.show_target(LayerRef("Layouts/Level 1.xml", "HUD"))
        self.pump()
        rows = {r.label: r for r in self.w.props.rows}
        rows["Parallax X"].commit("0")
        self.pump()
        lay = self.c2.layout("Level 1")
        hud = next(l for l in lay.layers() if l.name == "HUD")
        self.assertEqual(hud.parallax[0], 0)
        rows = {r.label: r for r in self.w.props.rows}
        rows["Name"].commit("Overlay")
        self.pump()
        self.assertIn("Overlay", [l.name for l in self.c2.layout("Level 1").layers()])
        self.assertTrue(any(r.label == "Name" and r.value == "Overlay" for r in self.w.props.rows))

    def test_animation_editor_edits(self):
        from linstruct.ui.editors import AnimationEditor
        d = AnimationEditor(self.w.ctx, "Player", self.w.actions.external, self.w)
        d.show()
        self.pump()
        self.assertEqual(d.frames.count(), 2)
        d._hotspot(0.25, 1.0)
        d._poly([(0, 0), (1, 0), (0.5, 1)])
        d.speed.setValue(9)
        d._anim_attr("speed", "9")
        self.pump()
        a = self.c2.object_type("Player").animations()[0]
        self.assertEqual(a.frames[0].get("hotspotX"), "0.25")
        self.assertEqual(len(a.frames[0].find("collision-poly")), 3)
        self.assertEqual(a.speed, 9)
        d._dup_frame()
        self.pump()
        self.assertEqual(len(self.c2.object_type("Player").animations()[0].frames), 3)
        self.w.ctx.undo.undo()
        self.pump()
        self.assertEqual(d.frames.count(), 2)            # the editor follows undo
        d.close()

    def test_dialogs_open(self):
        from linstruct.ui.editors import BehaviorsDialog, FamilyDialog, InsertObjectDialog, InstanceVariablesDialog
        InstanceVariablesDialog(self.w.ctx, "Player", self.w).refresh()
        b = BehaviorsDialog(self.w.ctx, "Player", self.w)
        self.assertEqual(b.list.count(), 1)
        f = FamilyDialog(self.w.ctx, "Buttons", None, self.w)
        self.assertEqual(f.members(), ["StartButton"])
        i = InsertObjectDialog(self.w.ctx, self.w)
        self.assertEqual(i.result_values()[0], "Sprite")
        if self.w.catalog:      # Mouse is already in the project: only one allowed
            ch = i.chooser
            it = ch.tree.findItems("Mouse", __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.MatchRecursive)[0]
            self.assertFalse(it.flags() & __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.ItemIsEnabled)


if __name__ == "__main__":
    unittest.main()
