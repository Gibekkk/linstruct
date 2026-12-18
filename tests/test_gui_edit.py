"""GUI for structural editing: ribbon, Projects bar menus, Properties bar editors, dialogs,
undo across tabs, family icons (their plugin's icon)."""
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
        from PySide6.QtCore import QEvent
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)      # really delete the window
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

    def test_family_icon_is_its_plugin_icon(self):
        from linstruct.ui import icons
        fam = self.c2.family("Buttons")
        icon = icons.type_pixmap(self.c2, "Buttons", 20).toImage()
        plugin = icons.addon_pixmap("plugin", fam.plugin, 20)
        if plugin is not None:
            self.assertEqual(icon, plugin.toImage())     # e.g. a Sprite family shows the Sprite icon
        # not the first member's own picture
        self.assertNotEqual(icon, icons.type_pixmap(self.c2, fam.members[0], 20).toImage())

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


    def test_image_editor(self):
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtGui import QColor, QImage
        from linstruct.model import edit as E
        from linstruct.ui.image_editor import ImageEditor
        saved = []
        ed = ImageEditor(E.placeholder_png(10, 8), "test", saved.append, self.w)
        c = ed.canvas
        ed.set_colour(QColor(255, 0, 0))
        ed.push_undo()
        ed.tool = "pencil"
        c._stroke(QPoint(1, 1), QPoint(4, 1))
        self.assertEqual(ed.img.pixelColor(3, 1), QColor(255, 0, 0))
        ed.undo()
        self.assertNotEqual(ed.img.pixelColor(3, 1), QColor(255, 0, 0))
        ed.redo()
        self.assertEqual(ed.img.pixelColor(3, 1), QColor(255, 0, 0))
        ed.set_colour(QColor(0, 255, 0))
        ed.push_undo()
        c._flood(QPoint(5, 5))                       # the inside of the placeholder
        self.assertEqual(ed.img.pixelColor(5, 5), QColor(0, 255, 0))
        self.assertNotEqual(ed.img.pixelColor(0, 0), QColor(0, 255, 0))   # border untouched
        c.selection = QRect(2, 2, 3, 3)
        ed.crop()
        self.assertEqual((ed.img.width(), ed.img.height()), (3, 3))
        ed.transform("cw")
        img = QImage(ed.img)
        ed.transform("h")
        self.assertEqual(ed.img.pixelColor(0, 0), img.pixelColor(2, 0))
        ed.save()
        self.assertEqual(len(saved), 1)
        self.assertEqual(E.png_size(saved[0]), (3, 3))
        # saving into the project is one undo step
        self.edit(lambda: E.set_texture(self.c2, "Ground", saved[0]))
        self.assertEqual(E.png_size(self.w.ctx.proj.files["Textures/Ground.png"]), (3, 3))
        self.w.ctx.undo.undo()
        self.pump()
        self.assertNotEqual(E.png_size(self.w.ctx.proj.files["Textures/Ground.png"]), (3, 3))

    def test_effects_and_container_dialogs(self):
        from linstruct.model import edit as E
        from linstruct.model.aces import parse_effect_xml
        from linstruct.ui.editors import ContainerDialog, EffectsDialog
        from test_edit import GLOW_XML
        if not self.w.catalog:
            self.w.ctx.catalog = self.w.catalog
        self.w.ctx.catalog.effects["glowtest"] = parse_effect_xml(GLOW_XML)
        self.edit(lambda: E.add_effect(self.c2, self.w.ctx.catalog, "Player", "glowtest"))
        d = EffectsDialog(self.w.ctx, "Player", self.w)
        self.assertEqual(d.list.count(), 1)
        inst = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Player")
        self.w.props.show_target(inst)
        self.pump()
        labels = [r.label for r in self.w.props.rows]
        self.assertIn("Glowtest", labels)
        self.assertIn("Fallback", labels)
        # per-instance parameter from the Properties bar (percent shown as 0-100)
        row = next(r for r in self.w.props.rows if r.label.strip() == "Intensity")
        self.assertEqual(row.value, "25")
        row.commit("80")
        self.pump()
        self.assertEqual(E.effect_params(self.c2, self.w.ctx.catalog, "Player", "Glowtest", inst.uid)[0][3], 0.8)
        self.w.ctx.undo.undo()
        self.pump()
        self.assertEqual(E.effect_params(self.c2, self.w.ctx.catalog, "Player", "Glowtest", inst.uid)[0][3], 0.25)
        # layer effects: dialog with a parameter editor, and rows in the layer's properties
        owner = ("layer", "Level 1", "Main")
        self.edit(lambda: E.add_effect(self.c2, self.w.ctx.catalog, owner, "glowtest"))
        ld = EffectsDialog(self.w.ctx, owner, self.w)
        self.assertEqual(ld.list.count(), 1)
        self.assertEqual(ld.params.rowCount(), 2)
        spin = ld.params.itemAt(0, ld.params.ItemRole.FieldRole).widget()
        spin.setValue(50)
        self.pump()
        self.assertEqual(E.effect_params(self.c2, self.w.ctx.catalog, owner, "Glowtest")[0][3], 0.5)
        from linstruct.ui.properties import LayerRef
        self.w.props.show_target(LayerRef("Layouts/Level 1.xml", "Main"))
        self.pump()
        self.assertTrue(any(r.label.strip() == "Intensity" and r.value == "50" for r in self.w.props.rows))
        cd = ContainerDialog(self.w.ctx, "Player", self.w)
        for i in range(cd.list.count()):
            if cd.list.item(i).data(0x0100) == "Score":
                cd.list.item(i).setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Checked)
        cd.accept()
        self.pump()
        self.assertEqual(sorted(E.container_of(self.c2, "Score")), ["Player", "Score"])
        self.w.props.show_target(self.c2.object_type("Player"))
        self.pump()
        self.assertTrue(any(r.label == "Container" and r.value == "Score" for r in self.w.props.rows))


    def test_layout_panning(self):
        from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
        from PySide6.QtGui import QKeyEvent, QMouseEvent
        from PySide6.QtWidgets import QApplication
        self.w.open_layout(self.c2.layout("Level 1"))
        self.pump()
        v = self.w.current_layout_view()
        v.resize(400, 300)
        v.set_zoom(2.0)
        self.pump()
        vp = v.viewport()
        hb, vb = v.horizontalScrollBar(), v.verticalScrollBar()
        hb.setValue((hb.minimum() + hb.maximum()) // 2)
        vb.setValue((vb.minimum() + vb.maximum()) // 2)

        def mouse(kind, pos, button, buttons):
            ev = QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)), button, buttons, Qt.NoModifier)
            QApplication.sendEvent(vp, ev)

        menus = []
        v.menu_hook = lambda view, scene_pos, gpos: menus.append(scene_pos)
        # right-drag pans; the layout follows the mouse (drag right/down: the view goes left/up)
        h0, v0 = hb.value(), vb.value()
        mouse(QEvent.MouseButtonPress, QPoint(100, 100), Qt.RightButton, Qt.RightButton)
        mouse(QEvent.MouseMove, QPoint(130, 120), Qt.NoButton, Qt.RightButton)
        mouse(QEvent.MouseMove, QPoint(160, 140), Qt.NoButton, Qt.RightButton)
        mouse(QEvent.MouseButtonRelease, QPoint(160, 140), Qt.RightButton, Qt.NoButton)
        self.assertLess(hb.value(), h0)
        self.assertLess(vb.value(), v0)
        self.assertEqual(menus, [])                      # a drag doesn't open the menu
        # a right click that doesn't move opens the menu
        mouse(QEvent.MouseButtonPress, QPoint(50, 50), Qt.RightButton, Qt.RightButton)
        mouse(QEvent.MouseButtonRelease, QPoint(50, 50), Qt.RightButton, Qt.NoButton)
        self.assertEqual(len(menus), 1)
        # Space + left-drag pans even when another panel has the keyboard focus
        self.w.props.setFocus()
        vp.setAttribute(Qt.WA_UnderMouse, True)
        QApplication.sendEvent(self.w.props, QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier, " "))
        self.assertTrue(v._space)
        h1 = hb.value()
        sel = list(v.scene_.selectedItems())
        mouse(QEvent.MouseButtonPress, QPoint(200, 150), Qt.LeftButton, Qt.LeftButton)
        mouse(QEvent.MouseMove, QPoint(150, 150), Qt.NoButton, Qt.LeftButton)
        mouse(QEvent.MouseButtonRelease, QPoint(150, 150), Qt.LeftButton, Qt.NoButton)
        self.assertGreater(hb.value(), h1)              # dragged left: the view moved right
        self.assertEqual(list(v.scene_.selectedItems()), sel)     # it didn't select or drag anything
        QApplication.sendEvent(self.w.props, QKeyEvent(QEvent.KeyRelease, Qt.Key_Space, Qt.NoModifier, " "))
        self.assertFalse(v._space)
        # middle-drag no longer pans
        h2 = hb.value()
        mouse(QEvent.MouseButtonPress, QPoint(100, 100), Qt.MiddleButton, Qt.MiddleButton)
        mouse(QEvent.MouseMove, QPoint(160, 100), Qt.NoButton, Qt.MiddleButton)
        mouse(QEvent.MouseButtonRelease, QPoint(160, 100), Qt.MiddleButton, Qt.NoButton)
        self.assertEqual(hb.value(), h2)
        vp.setAttribute(Qt.WA_UnderMouse, False)


    def test_double_click_layout_inserts_object_there(self):
        from unittest import mock
        self.w.open_layout(self.c2.layout("Level 1"))
        self.pump()
        v = self.w.current_layout_view()
        with mock.patch.object(self.w.actions, "insert_object") as ins:
            v.double_click_hook(v, None, 123.0, 45.0)
        ins.assert_called_once_with("Level 1", v.current_layer, (123.0, 45.0))
        inst = next(i for i in v.layout.all_instances() if i.type == "Player")
        with mock.patch.object(self.w.actions, "edit_animations") as anim:
            v.double_click_hook(v, inst, 0, 0)
        anim.assert_called_once_with("Player")
        # a real double-click on empty space reaches the hook
        from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        calls = []
        v.double_click_hook = lambda view, i, x, y: calls.append(i)
        v.resize(400, 300)
        v.centerOn(-400, -400)                      # outside the layout: nothing under the mouse
        self.pump()
        vp = v.viewport()
        pos = QPoint(20, 20)
        QApplication.sendEvent(vp, QMouseEvent(QEvent.MouseButtonDblClick, QPointF(pos), QPointF(vp.mapToGlobal(pos)),
                                               Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(calls, [None])

    def test_home_ribbon_buttons_are_big(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QToolButton
        styles = {b.defaultAction().text().replace("&", ""): b.toolButtonStyle()
                  for b in self.w.ribbon.findChildren(QToolButton) if b.defaultAction() is not None}
        for name in ("Export project…", "Add layer", "Save as…", "Save", "Run layout", "New object"):
            self.assertEqual(styles.get(name), Qt.ToolButtonTextUnderIcon, name)

    def test_themes(self):
        from PySide6.QtWidgets import QApplication
        from linstruct.ui import event_view, theme
        from linstruct.ui.preferences import PreferencesDialog
        app = QApplication.instance()
        es = self.c2.event_sheets()[0]
        self.w.open_sheet(es)
        self.pump()
        try:
            for key, _label in theme.labels():
                theme.apply_theme(app, key)
                self.pump()
                self.assertEqual(theme.current_name, key)
                self.assertEqual(event_view.C["bg"], theme.event_colors()["bg"])
                self.assertEqual(app.palette().window().color().name(), theme.P["base"])
            # Preferences previews live and Cancel puts the old theme back
            theme.apply_theme(app, "catppuccin-frappe")
            d = PreferencesDialog(self.w, "")
            d.theme.setCurrentIndex(d.theme.findData("catppuccin-latte"))
            self.assertEqual(theme.current_name, "catppuccin-latte")
            d.reject()
            self.assertEqual(theme.current_name, "catppuccin-frappe")
            # OK saves it
            d = PreferencesDialog(self.w, "")
            d.theme.setCurrentIndex(d.theme.findData("catppuccin-mocha"))
            d._accept()
            self.assertEqual(theme.saved_name(), "catppuccin-mocha")
        finally:
            from PySide6.QtCore import QSettings
            QSettings("Linstruct", "Linstruct").remove("theme")
            theme.apply_theme(app, theme.DEFAULT)

    @unittest.skipUnless((C2 / "exporters" / "html5" / "preview.js").is_file(), "no Construct 2 install")
    def test_import_construct2_files(self):
        from unittest import mock
        from PySide6.QtWidgets import QMessageBox
        from linstruct import c2import
        from linstruct.ui import c2files, folders
        from linstruct.ui.preferences import PreferencesDialog
        data = self.tmp / "data"
        saved = self.w.settings.value("c2_install", "")

        class FakeDialog:                      # the user picks the Construct 2 folder and clicks Import
            def __init__(self, parent, suggested=""):
                self.meta = None

            def exec(self):
                self.meta = c2import.import_from(str(C2))
                return True
        try:
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(data)}), \
                    mock.patch.object(c2files, "ImportDialog", FakeDialog), \
                    mock.patch.object(QMessageBox, "information"), \
                    mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                    mock.patch.object(folders, "guess_c2_install", return_value=""):
                os.environ.pop("LINSTRUCT_C2_INSTALL", None)
                self.assertTrue(self.w.import_construct2())
                copy = str(data / "linstruct" / "construct2")
                self.assertEqual(self.w.ctx.c2_install, copy)
                self.assertTrue(self.w.catalog)
                self.assertIn("Imported", c2files.status_text())
                p = PreferencesDialog(self.w, self.w.ctx.c2_install)
                self.assertTrue(p.remove_button.isEnabled())
                p.reject()
                # removing the copy forgets it; with nothing else found there's no install
                self.w.remove_imported_construct2()
                self.assertIsNone(c2import.imported_dir())
                self.assertEqual(self.w.ctx.c2_install, "")
                # the first-launch offer: "Don't ask again" is remembered
                self.w.settings.remove("import_offered")
                self.w.ctx.c2_install = str(C2)
                with mock.patch.object(QMessageBox, "exec") as ex, \
                        mock.patch.object(QMessageBox, "clickedButton",
                                          new=lambda box: box.buttons()[-1]):
                    self.w.offer_import()
                    self.assertEqual(ex.call_count, 1)
                    self.assertEqual(self.w.settings.value("import_offered"), "1")
                    self.assertIsNone(c2import.imported_dir())          # declined: nothing copied
                    self.w.offer_import()
                    self.assertEqual(ex.call_count, 1)
        finally:
            self.w.settings.remove("import_offered")
            if saved:
                self.w.settings.setValue("c2_install", saved)
            else:
                self.w.settings.remove("c2_install")

    def test_export_folder(self):
        from unittest import mock
        from PySide6.QtCore import QSettings
        from linstruct.ui import folders
        from linstruct.ui.export_dialog import ExportDialog
        from linstruct.ui.preferences import PreferencesDialog
        s = QSettings("Linstruct", "Linstruct")
        proj = str(self.tmp / "r.capx")
        exports = self.tmp / "exports"
        exports.mkdir()
        try:
            s.remove("exports_dir")
            s.remove(folders._project_key(proj))
            os.environ.pop(folders.ENV_EXPORTS, None)
            # nothing set: next to the project
            self.assertEqual(folders.export_target(s, proj), str(self.tmp / "r-html5"))
            # Preferences: "Export projects to"
            p = PreferencesDialog(self.w, self.w.ctx.c2_install)
            p.exports.setText(str(exports))
            p._accept()
            self.assertEqual(s.value("exports_dir"), str(exports))
            d = ExportDialog(self.w, proj, False)
            self.assertEqual(d.folder.text(), str(exports / "r-html5"))
            # after exporting somewhere else, this project keeps that folder; others don't
            d.folder.setText(str(self.tmp / "custom"))
            d._accept()
            self.assertEqual(folders.export_target(s, proj), str(self.tmp / "custom"))
            self.assertEqual(folders.export_target(s, str(self.tmp / "other.capx")), str(exports / "other-html5"))
            # Nix exportDir wins over Preferences and locks the row; a missing one is ignored
            nix = self.tmp / "nix-exports"
            nix.mkdir()
            with mock.patch.dict(os.environ, {folders.ENV_EXPORTS: str(nix)}):
                self.assertEqual(folders.export_target(s, str(self.tmp / "b.capx")), str(nix / "b-html5"))
                p2 = PreferencesDialog(self.w, self.w.ctx.c2_install)
                self.assertFalse(p2.exports.isEnabled() and p2.exports.parentWidget().isEnabled())
                p2.reject()
            with mock.patch.dict(os.environ, {folders.ENV_EXPORTS: str(self.tmp / "gone")}):
                self.assertEqual(folders.export_target(s, str(self.tmp / "b.capx")), str(exports / "b-html5"))
            # a bad folder is refused
            p3 = PreferencesDialog(self.w, self.w.ctx.c2_install)
            p3.exports.setText(str(self.tmp / "nope"))
            p3._accept()
            self.assertIn("export folder", p3.err.text())
            p3.reject()
        finally:
            s.remove("exports_dir")
            s.remove(folders._project_key(proj))
            s.remove("theme")

    def test_declared_folders_fall_back_when_missing(self):
        import os
        import tempfile
        from unittest import mock
        from PySide6.QtCore import QSettings
        from linstruct.ui import folders, theme
        s = QSettings("Linstruct", "Linstruct")
        s.remove("projects_dir")
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "c2")
            os.makedirs(os.path.join(fake, "exporters", "html5", "plugins"))
            with mock.patch.dict(os.environ, {"LINSTRUCT_C2_INSTALL": fake, "LINSTRUCT_PROJECTS_DIR": d,
                                              "LINSTRUCT_THEME": "catppuccin-latte"}):
                self.assertEqual(folders.c2_install(s), fake)
                self.assertTrue(folders.c2_install_locked())
                self.assertEqual(folders.projects_dir(s), d)
                self.assertEqual(theme.saved_name(), "catppuccin-latte")
                self.assertTrue(theme.theme_locked())
            # set but missing: the usual behaviour
            with mock.patch.dict(os.environ, {"LINSTRUCT_C2_INSTALL": os.path.join(d, "nope"),
                                              "LINSTRUCT_PROJECTS_DIR": os.path.join(d, "nope"),
                                              "LINSTRUCT_THEME": "no-such-theme"}):
                s.setValue("c2_install", fake)
                self.assertEqual(folders.c2_install(s), fake)          # from Preferences
                self.assertFalse(folders.c2_install_locked())
                s.setValue("last_dir", d)
                self.assertEqual(folders.projects_dir(s), d)           # the last folder used
                self.assertFalse(theme.theme_locked())
            s.remove("c2_install")
            s.remove("last_dir")


if __name__ == "__main__":
    unittest.main()
