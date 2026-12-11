"""Structural edits (model/edit.py): objects, families, variables, behaviors, layouts, sheets,
layers, files and animations, each as one undoable step that keeps the project consistent."""
import os
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))
sys.path.insert(0, str(ROOT / "tests"))

from linstruct.model import edit as E  # noqa: E402
from linstruct.model.aces import Catalog  # noqa: E402
from linstruct.model.c2 import C2Project  # noqa: E402
from linstruct.model.project import Project  # noqa: E402

RICH = ROOT / "tests" / "fixtures" / "rich.capx"
C2 = Path(os.environ.get("LINSTRUCT_C2", ROOT / "c2-reference"))
CAT = Catalog.load(str(C2)) if (C2 / "exporters" / "html5").is_dir() else None


def setUpModule():
    if not RICH.exists():
        import make_fixture
        make_fixture.build_rich(RICH)


def aces(c2):
    out = []
    for es in c2.event_sheets():
        for a in es.el.iter():
            if a.tag in ("condition", "action"):
                out.append((es.name, a.get("type"), a.get("behavior"), a.get("name"),
                            [p.text for p in a.findall("param")]))
    return out


class EditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(RICH, self.tmp / "r.capx")
        self.proj = Project.open(self.tmp / "r.capx")
        self.c2 = C2Project(self.proj)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def step(self, fn):
        """Run fn as one edit; returns (before, after) states for undo/redo checks."""
        before = self.proj.begin_edit()
        try:
            fn()
        except Exception:
            self.proj.abort_edit(before)
            raise
        return before, self.proj.end_edit(before)

    def undo(self, st):
        self.proj.apply_state(st[0], st[1])

    def redo(self, st):
        self.proj.apply_state(st[1], st[0])

    def reopen(self):
        self.proj.save()
        self.proj = Project.open(self.tmp / "r.capx")
        self.c2 = C2Project(self.proj)

    # ---- objects ----
    def test_insert_sprite_place_and_undo(self):
        st = self.step(lambda: E.insert_object(self.c2, CAT, "Sprite", "Enemy"))
        t = self.c2.object_type("Enemy")
        self.assertIsNotNone(t)
        self.assertTrue(self.proj.has("Animations/Enemy/Default/000.png"))
        st2 = self.step(lambda: E.place_instance(self.c2, CAT, "Level 1", "Main", "Enemy", 100, 50))
        insts = [i for i in self.c2.layout("Level 1").all_instances() if i.type == "Enemy"]
        self.assertEqual(len(insts), 1)
        self.assertEqual(insts[0].world("x"), 100)
        self.assertEqual(insts[0].world("width"), 64)
        self.undo(st2)
        self.undo(st)
        self.assertIsNone(self.c2.object_type("Enemy"))
        self.assertFalse(self.proj.has("Animations/Enemy/Default/000.png"))
        self.redo(st)
        self.assertIsNotNone(self.c2.object_type("Enemy"))
        self.reopen()
        self.assertIsNotNone(self.c2.object_type("Enemy"))
        self.assertTrue(self.proj.has("Animations/Enemy/Default/000.png"))

    def test_insert_rejects_duplicates_and_bad_names(self):
        with self.assertRaises(E.EditError):
            self.step(lambda: E.insert_object(self.c2, CAT, "Sprite", "Player"))
        with self.assertRaises(E.EditError):
            self.step(lambda: E.insert_object(self.c2, CAT, "Sprite", "bad name"))
        name = None

        def f():
            nonlocal name
            name = E.insert_object(self.c2, CAT, "Sprite")
        self.step(f)
        self.assertTrue(name.startswith("Sprite"))
        if CAT is not None:
            with self.assertRaises(E.EditError):    # only one Mouse
                self.step(lambda: E.insert_object(self.c2, CAT, "Mouse"))

    def test_rename_object_everywhere(self):
        st = self.step(lambda: E.rename_object(self.c2, CAT, "Player", "Hero"))
        self.assertIsNone(self.c2.object_type("Player"))
        self.assertIsNotNone(self.c2.object_type("Hero"))
        self.assertTrue(self.proj.has("Animations/Hero/Run/000.png"))
        self.assertFalse(self.proj.has("Animations/Player/Run/000.png"))
        types = {i.type for l in self.c2.layouts() for i in l.all_instances()}
        self.assertIn("Hero", types)
        self.assertNotIn("Player", types)
        a = aces(self.c2)
        self.assertIn(("Level", "Mouse", None, "Cursor is over object", ["Hero"]), a)
        self.assertIn(("Level", "Hero", "Platform", "Set max speed", ["speed * 33"]), a)
        self.undo(st)
        self.assertIsNotNone(self.c2.object_type("Player"))
        self.assertIn(("Level", "Mouse", None, "Cursor is over object", ["Player"]), aces(self.c2))

    def test_rename_inside_expressions(self):
        es = self.c2.event_sheet("Level")
        act = next(a for a in es.el.iter("action") if a.get("name") == "Set text")
        act.find("param").text = '"x" & Player.X & Player(0).Platform.Speed & PlayerX & Score.Text'
        self.step(lambda: E.rename_object(self.c2, CAT, "Player", "Hero"))
        act = next(a for a in self.c2.event_sheet("Level").el.iter("action") if a.get("name") == "Set text")
        self.assertEqual(act.find("param").text, '"x" & Hero.X & Hero(0).Platform.Speed & PlayerX & Score.Text')

    def test_delete_object_removes_instances_events_files(self):
        st = self.step(lambda: E.delete_object(self.c2, CAT, "Player"))
        self.assertIsNone(self.c2.object_type("Player"))
        self.assertFalse(any(i.type == "Player" for l in self.c2.layouts() for i in l.all_instances()))
        self.assertFalse(any("Player" in (a[1], *a[4]) for a in aces(self.c2)))
        self.assertFalse(self.proj.has("Animations/Player/Run/000.png"))
        self.undo(st)
        self.assertTrue(self.proj.has("Animations/Player/Run/000.png"))
        self.assertTrue(any(i.type == "Player" for l in self.c2.layouts() for i in l.all_instances()))

    def test_delete_last_member_deletes_family(self):
        self.step(lambda: E.delete_object(self.c2, CAT, "StartButton"))
        self.assertIsNone(self.c2.family("Buttons"))
        self.assertFalse(any(a[1] == "Buttons" or "Buttons" in a[4] for a in aces(self.c2)))

    def test_clone_object(self):
        self.step(lambda: E.clone_object(self.c2, CAT, "Player", "Player2"))
        t = self.c2.object_type("Player2")
        self.assertEqual([b.get("name") for b in t.behaviors()], ["Platform"])
        self.assertTrue(self.proj.has("Animations/Player2/Run/001.png"))
        sids = [e.get("sid") for e in self.c2.root.iter() if e.get("sid")]
        self.assertEqual(len(sids), len(set(sids)))

    # ---- families ----
    def test_family_create_members_vars_behaviors(self):
        self.step(lambda: E.insert_object(self.c2, CAT, "Sprite", "Coin"))
        self.step(lambda: E.place_instance(self.c2, CAT, "Level 1", "Main", "Coin", 10, 10))
        self.step(lambda: E.new_family(self.c2, CAT, "Pickups", ["Coin"]))
        with self.assertRaises(E.EditError):
            self.step(lambda: E.set_family_members(self.c2, CAT, "Pickups", ["Coin", "Score"]))  # Text != Sprite
        self.step(lambda: E.add_instance_variable(self.c2, "Pickups", "value", "number", "5"))
        coin = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Coin")
        self.assertEqual(coin.el.find("instance-variables").find("value").text, "5")
        self.step(lambda: E.add_behavior(self.c2, CAT, "Pickups", "Sin" if CAT else "Sin", "Wobble"))
        coin = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Coin")
        self.assertEqual([b.get("type") for b in coin.el.iter("behavior-instance")], ["Wobble"])
        # adding a member gives its instances the family's variables and behaviors
        self.step(lambda: E.set_family_members(self.c2, CAT, "Pickups", ["Coin", "Player"]))
        pl = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Player")
        self.assertEqual(pl.el.find("instance-variables").find("value").text, "0")
        self.assertIn("Wobble", [b.get("type") for b in pl.el.iter("behavior-instance")])
        # removing it takes them away again
        self.step(lambda: E.set_family_members(self.c2, CAT, "Pickups", ["Coin"]))
        pl = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Player")
        self.assertNotIn("Wobble", [b.get("type") for b in pl.el.iter("behavior-instance")])
        self.step(lambda: E.rename_object(self.c2, CAT, "Pickups", "Loot"))
        self.assertIsNotNone(self.c2.family("Loot"))
        self.step(lambda: E.delete_object(self.c2, CAT, "Loot"))
        self.assertIsNone(self.c2.family("Loot"))
        coin = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Coin")
        self.assertIsNone(coin.el.find("instance-variables"))

    # ---- instance variables ----
    def test_instance_variable_add_rename_retype_delete(self):
        self.step(lambda: E.add_instance_variable(self.c2, "Player", "hp", "number", "3"))
        insts = [i for l in self.c2.layouts() for i in l.all_instances() if i.type == "Player"]
        self.assertTrue(all(i.el.find("instance-variables").find("hp").text == "3" for i in insts))
        es = self.c2.event_sheet("Level")
        act = next(a for a in es.el.iter("action") if a.get("name") == "Set max speed")
        act.find("param").text = "Player.hp * 10 + Self.hp"
        self.step(lambda: E.edit_instance_variable(self.c2, CAT, "Player", "hp", new_name="health"))
        act = next(a for a in self.c2.event_sheet("Level").el.iter("action") if a.get("name") == "Set max speed")
        self.assertEqual(act.find("param").text, "Player.health * 10 + Self.health")
        insts = [i for l in self.c2.layouts() for i in l.all_instances() if i.type == "Player"]
        self.assertTrue(all(i.el.find("instance-variables").find("health") is not None for i in insts))
        self.step(lambda: E.edit_instance_variable(self.c2, CAT, "Player", "health", vtype="boolean"))
        insts = [i for l in self.c2.layouts() for i in l.all_instances() if i.type == "Player"]
        self.assertTrue(all(i.el.find("instance-variables").find("health").text in ("true", "false") for i in insts))
        self.step(lambda: E.delete_instance_variable(self.c2, CAT, "Player", "health"))
        self.assertFalse(any(a[3] == "Set max speed" for a in aces(self.c2)))   # it used the variable
        with self.assertRaises(E.EditError):
            self.step(lambda: E.add_instance_variable(self.c2, "Player", "1", "number"))

    # ---- behaviors ----
    def test_behavior_add_rename_delete(self):
        self.step(lambda: E.add_behavior(self.c2, CAT, "Player", "Bullet"))
        insts = [i for l in self.c2.layouts() for i in l.all_instances() if i.type == "Player"]
        self.assertTrue(all("Bullet" in [b.get("type") for b in i.el.iter("behavior-instance")] for i in insts))
        self.assertIn("Bullet", [c.get("id") for c in self.c2.root.find("used-behaviors")])
        self.step(lambda: E.rename_behavior(self.c2, CAT, "Player", "Platform", "Plat"))
        self.assertIn(("Level", "Player", "Plat", "Set max speed", ["speed * 33"]), aces(self.c2))
        self.step(lambda: E.delete_behavior(self.c2, CAT, "Player", "Plat"))
        self.assertFalse(any(a[2] == "Plat" for a in aces(self.c2)))
        self.assertNotIn("Platform", [c.get("id") for c in self.c2.root.find("used-behaviors")])

    # ---- layouts, sheets, folders ----
    def test_layouts_and_sheets(self):
        self.step(lambda: E.new_layout(self.c2, "Boss"))
        self.assertIsNotNone(self.c2.layout("Boss"))
        self.assertEqual(self.c2.layout("Boss").event_sheet, "Boss")
        self.assertIsNotNone(self.c2.event_sheet("Boss"))
        st = self.step(lambda: E.rename_layout(self.c2, CAT, "Menu Page", "Title"))
        self.assertIn(("Button Functions", "System", None, "Go to layout", ["Title"]), aces(self.c2))
        self.assertTrue(self.proj.has("Layouts/Title.xml"))
        self.undo(st)
        self.assertTrue(self.proj.has("Layouts/Menu Page.xml"))
        self.assertIn(("Button Functions", "System", None, "Go to layout", ["Menu Page"]), aces(self.c2))
        self.redo(st)
        self.step(lambda: E.rename_event_sheet(self.c2, "Button Functions", "Buttons Logic"))
        inc = [i.text for i in self.c2.event_sheet("Menu Page").el.iter("include")]
        self.assertEqual(inc, ["Buttons Logic"])
        self.step(lambda: E.duplicate_layout(self.c2, "Level 1", "Level 2"))
        uids = [i.uid for l in self.c2.layouts() for i in l.all_instances()]
        self.assertEqual(len(uids), len(set(uids)))
        self.step(lambda: E.delete_layout(self.c2, CAT, "Title"))
        self.assertFalse(any(a[3] == "Go to layout" for a in aces(self.c2)))
        self.step(lambda: E.delete_event_sheet(self.c2, "Buttons Logic"))
        self.assertEqual([i.text for i in self.c2.event_sheet("Menu Page").el.iter("include")], [])
        self.step(lambda: E.new_folder(self.c2, "layouts", (), "Levels"))
        self.step(lambda: E.move_to_folder(self.c2, "layouts", "Level 2", ("Levels",)))
        self.reopen()
        tree = self.c2.tree()[0]
        sub = next(c for c in tree.children if getattr(c, "name", "") == "Levels")
        self.assertEqual([l.name for l in sub.children], ["Level 2"])

    # ---- layers ----
    def test_layers(self):
        self.step(lambda: E.add_layer(self.c2, "Menu Page", "UI"))
        self.assertEqual([l.name for l in self.c2.layout("Menu Page").layers()], ["Layer 0", "UI"])
        self.step(lambda: E.move_layer(self.c2, "Menu Page", "UI", -1))
        self.assertEqual([l.name for l in self.c2.layout("Menu Page").layers()], ["UI", "Layer 0"])
        self.step(lambda: E.rename_layer(self.c2, "Menu Page", "UI", "Overlay"))
        uid = self.c2.layout("Menu Page").layers()[1].instances()[0].uid
        self.step(lambda: E.move_instances_to_layer(self.c2, "Menu Page", [uid], "Overlay"))
        self.assertEqual(self.c2.layout("Menu Page").layers()[0].instances()[0].uid, uid)
        self.step(lambda: E.delete_layer(self.c2, "Menu Page", "Layer 0"))
        with self.assertRaises(E.EditError):
            self.step(lambda: E.delete_layer(self.c2, "Menu Page", "Overlay"))

    # ---- files ----
    def test_import_and_remove_files(self):
        self.step(lambda: E.import_file(self.c2, "sounds", "jump.ogg", b"OggS fake"))
        self.assertTrue(self.proj.has("Sounds/jump.ogg"))
        self.assertIn("jump.ogg", [f.get("name") for f in self.c2.root.find("sounds-folder").iter("file")])
        with self.assertRaises(E.EditError):
            self.step(lambda: E.import_file(self.c2, "music", "notes.txt", b"x"))
        self.step(lambda: E.remove_project_file(self.c2, "sounds", "jump.ogg"))
        self.assertFalse(self.proj.has("Sounds/jump.ogg"))

    # ---- animations ----
    def test_animations_and_frames(self):
        png = E.placeholder_png(10, 20)
        self.step(lambda: E.add_animation(self.c2, "Player", "Jump", png))
        self.assertTrue(self.proj.has("Animations/Player/Jump/000.png"))
        self.step(lambda: E.add_frame(self.c2, "Player", "Jump", E.placeholder_png(5, 5), 0))
        self.assertEqual(E.png_size(self.proj.files["Animations/Player/Jump/000.png"]), (5, 5))
        self.assertEqual(E.png_size(self.proj.files["Animations/Player/Jump/001.png"]), (10, 20))
        self.step(lambda: E.move_frame(self.c2, "Player", "Jump", 0, 1))
        self.assertEqual(E.png_size(self.proj.files["Animations/Player/Jump/000.png"]), (10, 20))
        self.step(lambda: E.set_frame(self.c2, "Player", "Jump", 0, hotspot=(0.5, 1.0),
                                      image_points=[("Gun", 1.0, 0.5)], collision=[(0, 0), (1, 0), (1, 1)]))
        fr = self.c2.object_type("Player").animation("Jump").frames[0]
        self.assertEqual(fr.get("hotspotY"), "1")
        self.assertEqual(len(fr.find("collision-poly")), 3)
        self.step(lambda: E.delete_frame(self.c2, "Player", "Jump", 1))
        self.assertFalse(self.proj.has("Animations/Player/Jump/001.png"))
        self.step(lambda: E.rename_animation(self.c2, "Player", "Jump", "Leap"))
        self.assertTrue(self.proj.has("Animations/Player/Leap/000.png"))
        self.step(lambda: E.set_animation_attr(self.c2, "Player", "Leap", "speed", "12"))
        self.step(lambda: E.delete_animation(self.c2, "Player", "Leap"))
        self.assertFalse(self.proj.has("Animations/Player/Leap/000.png"))
        self.reopen()
        self.assertEqual([a.name for a in self.c2.object_type("Player").animations()], ["Run"])

    def test_untouched_documents_are_not_kept(self):
        st = self.step(lambda: E.rename_layer(self.c2, "Menu Page", "Layer 0", "Base"))
        self.assertEqual(set(st[1].docs), {"Layouts/Menu Page.xml"})



    # ---- containers ----
    def test_containers(self):
        self.step(lambda: E.insert_object(self.c2, CAT, "Sprite", "Gun"))
        self.step(lambda: E.set_container(self.c2, "Player", ["Gun"]))
        self.assertEqual(sorted(E.container_of(self.c2, "Gun")), ["Gun", "Player"])
        self.assertEqual(sorted(E.container_of(self.c2, "Player")), ["Gun", "Player"])
        uid = None

        def place():
            nonlocal uid
            uid = E.place_instance(self.c2, CAT, "Level 1", "Main", "Player", 10, 20)
        self.step(place)
        types = [i.type for i in self.c2.layout("Level 1").all_instances()]
        self.assertEqual(types.count("Gun"), 1)          # created together, like Construct 2
        self.step(lambda: E.rename_object(self.c2, CAT, "Gun", "Rifle"))
        self.assertEqual(sorted(E.container_of(self.c2, "Player")), ["Player", "Rifle"])
        self.step(lambda: E.insert_object(self.c2, CAT, "Sprite", "Hat"))
        self.step(lambda: E.set_container(self.c2, "Hat", ["Rifle"]))     # Rifle leaves Player's container
        self.assertEqual(E.container_of(self.c2, "Player"), [])
        self.assertEqual(sorted(E.container_of(self.c2, "Rifle")), ["Hat", "Rifle"])
        self.step(lambda: E.delete_object(self.c2, CAT, "Hat"))
        self.assertEqual(E.container_of(self.c2, "Rifle"), [])
        self.step(lambda: E.set_container(self.c2, "Rifle", ["Player"]))
        self.step(lambda: E.set_container(self.c2, "Rifle", []))
        self.assertEqual(E.container_of(self.c2, "Player"), [])
        with self.assertRaises(E.EditError):
            self.step(lambda: E.set_container(self.c2, "Player", ["Buttons"]))    # a family

    # ---- effects ----
    def _effects_cat(self):
        from linstruct.model.aces import Catalog, parse_effect_xml
        cat = Catalog()
        if CAT is not None:
            cat.plugins, cat.behaviors, cat.root = CAT.plugins, CAT.behaviors, CAT.root
        cat.effects["glowtest"] = parse_effect_xml(GLOW_XML)
        return cat

    def test_effects(self):
        cat = self._effects_cat()
        e = cat.effects["glowtest"]
        self.assertEqual((e.name, e.category, [p.uniform for p in e.params]), ("Glow test", "Blur", ["intensity", "radius"]))
        self.step(lambda: E.add_effect(self.c2, cat, "Player", "glowtest"))
        self.assertEqual(E.effect_names(self.c2, "Player"), ["Glowtest"])
        self.assertIn("glowtest", [c.get("id") for c in self.c2.root.find("used-effects")])
        insts = [i for l in self.c2.layouts() for i in l.all_instances() if i.type == "Player"]
        self.assertTrue(all([c.get("type") for c in i.el.iter("effect-instance")] == ["Glowtest"] for i in insts))
        self.assertTrue(all(i.el.find("effect-fallback") is not None for i in insts))
        es = self.c2.event_sheet("Level")
        act = next(a for a in es.el.iter("action") if a.get("name") == "Set max speed")
        act.find("param").text = '"Glowtest"'
        act.attrib.pop("behavior")          # an action of the object itself
        act.set("name", "Set effect parameter")
        self.step(lambda: E.rename_effect(self.c2, "Player", "Glowtest", "Shine"))
        self.assertEqual(E.effect_names(self.c2, "Player"), ["Shine"])
        act = next(a for a in self.c2.event_sheet("Level").el.iter("action") if a.get("name") == "Set effect parameter")
        self.assertEqual(act.find("param").text, '"Shine"')
        self.step(lambda: E.add_effect(self.c2, cat, "Player", "glowtest", "Second"))
        self.step(lambda: E.move_effect(self.c2, "Player", "Second", -1))
        self.assertEqual(E.effect_names(self.c2, "Player"), ["Second", "Shine"])
        inst = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Player")
        self.assertEqual([c.get("type") for c in inst.el.iter("effect-instance")], ["Second", "Shine"])
        self.step(lambda: E.delete_effect(self.c2, "Player", "Second"))
        self.step(lambda: E.delete_effect(self.c2, "Player", "Shine"))
        self.assertIsNone(self.c2.object_type("Player").el.find("effects"))
        self.assertNotIn("glowtest", [c.get("id") for c in self.c2.root.find("used-effects")])

    def test_effect_parameters_and_layer_layout_effects(self):
        cat = self._effects_cat()
        self.step(lambda: E.add_effect(self.c2, cat, "Player", "glowtest"))
        inst = next(i for i in self.c2.layout("Level 1").all_instances() if i.type == "Player")
        uid = inst.uid
        ps = E.effect_params(self.c2, cat, "Player", "Glowtest", uid)
        self.assertEqual([(p[0], p[3]) for p in ps], [("intensity", 0.25), ("radius", 3.0)])
        self.step(lambda: E.set_effect_param(self.c2, cat, "Player", "Glowtest", "radius", 7.5, uid))
        inst = next(i for i in self.c2.layout("Level 1").all_instances() if i.uid == uid)
        pe = next(inst.el.iter("effect-instance")).find("parameters")
        self.assertEqual([(c.tag, c.text) for c in pe], [("intensity", "0.25"), ("radius", "7.5")])
        with self.assertRaises(E.EditError):
            self.step(lambda: E.set_effect_param(self.c2, cat, "Player", "Glowtest", "nope", 1, uid))
        # layer
        lay = ("layer", "Level 1", "Main")
        self.step(lambda: E.add_effect(self.c2, cat, lay, "glowtest", "Haze"))
        self.step(lambda: E.add_effect(self.c2, cat, lay, "glowtest"))
        self.assertEqual(E.effect_names(self.c2, lay), ["Haze", "Glowtest"])
        self.step(lambda: E.set_effect_param(self.c2, cat, lay, "Haze", "intensity", 0.5))
        self.assertEqual(E.effect_params(self.c2, cat, lay, "Haze")[0][3], 0.5)
        self.step(lambda: E.move_effect(self.c2, lay, "Glowtest", -1))
        self.step(lambda: E.rename_effect(self.c2, lay, "Haze", "Mist"))
        self.assertEqual(E.effect_names(self.c2, lay), ["Glowtest", "Mist"])
        ly = next(l for l in self.c2.layout("Level 1").el.iter("layer") if l.get("name") == "Main")
        self.assertEqual(list(ly)[-1].tag, "effects")
        et = ly.find("effects")[1]
        self.assertEqual((et.get("name"), et.find("effect").get("id"), et.find("effect-instance").get("type")),
                         ("Mist", "glowtest", "Mist"))
        # layout
        lo = ("layout", "Level 1")
        self.step(lambda: E.add_effect(self.c2, cat, lo, "glowtest"))
        self.assertEqual(list(self.c2.layout("Level 1").el)[-1].tag, "effects")
        # used-effects stays until the last use is gone
        self.step(lambda: E.delete_effect(self.c2, "Player", "Glowtest"))
        self.step(lambda: E.delete_effect(self.c2, lay, "Mist"))
        self.step(lambda: E.delete_effect(self.c2, lay, "Glowtest"))
        self.assertIn("glowtest", [c.get("id") for c in self.c2.root.find("used-effects")])
        self.step(lambda: E.delete_effect(self.c2, lo, "Glowtest"))
        self.assertNotIn("glowtest", [c.get("id") for c in self.c2.root.find("used-effects")])

    def test_global_flag_is_an_attribute(self):
        self.step(lambda: E.set_global(self.c2, "Score", True))
        self.assertEqual(self.c2.object_type("Score").el.get("global"), "1")
        self.assertTrue(self.c2.object_type("Score").is_global)
        self.step(lambda: E.set_global(self.c2, "Score", False))
        self.assertFalse(self.c2.object_type("Score").is_global)


GLOW_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<c2effect>
    <id>glowtest</id>
    <name>Glow test</name>
    <category>Blur</category>
    <description>A synthetic effect for tests.</description>
    <extend-box-horizontal>2</extend-box-horizontal>
    <extend-box-vertical>2</extend-box-vertical>
    <cross-sampling>false</cross-sampling>
    <preserves-opaqueness>false</preserves-opaqueness>
    <animated>false</animated>
    <parameters>
        <param><name>Intensity</name><description>How strong</description><type>percent</type>
            <initial>0.25</initial><uniform>intensity</uniform></param>
        <param><name>Radius</name><description>Size</description><type>float</type>
            <initial>3</initial><uniform>radius</uniform></param>
    </parameters>
</c2effect>
"""

EX8 = C2 / "examples" / "8 direction 1 (simple movement).capx"


@unittest.skipIf(CAT is None or not EX8.is_file(), "no Construct 2 reference install")
class EditThenCompileTests(unittest.TestCase):
    def test_edited_project_still_compiles(self):
        from linstruct.build.compiler import Compiler
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copy(EX8, tmp / "e.capx")
            proj = Project.open(tmp / "e.capx")
            c2 = C2Project(proj)
            for fn in (lambda: E.insert_object(c2, CAT, "Sprite", "Enemy"),
                       lambda: E.place_instance(c2, CAT, "Layout 1", None, "Enemy", 5, 5),
                       lambda: E.add_behavior(c2, CAT, "Enemy", "Bullet"),
                       lambda: E.add_instance_variable(c2, "Enemy", "hp", "number", "2"),
                       lambda: E.insert_object(c2, CAT, "Keyboard"),
                       lambda: E.insert_object(c2, CAT, "TiledBg", "Floor"),
                       lambda: E.place_instance(c2, CAT, "Layout 1", None, "Floor", 0, 400),
                       lambda: E.new_family(c2, CAT, "Movers", ["Player", "Enemy"]),
                       lambda: E.add_behavior(c2, CAT, "Movers", "Sin"),
                       lambda: E.rename_object(c2, CAT, "Player", "Hero"),
                       lambda: E.rename_behavior(c2, CAT, "Hero", "8Direction", "Move"),
                       lambda: E.new_layout(c2, "Boss")):
                st = proj.begin_edit()
                fn()
                proj.end_edit(st)
            build = Compiler(proj, CAT).compile()
            types = [t[0] for t in build.data["project"][3]]
            self.assertIn("Hero", types)
            self.assertIn("Floor", types)
            # effects and containers compile too (synthetic effect definition)
            from linstruct.model.aces import Catalog, parse_effect_xml
            cat = Catalog()
            cat.plugins, cat.behaviors, cat.root = CAT.plugins, CAT.behaviors, CAT.root
            cat.effects["glowtest"] = parse_effect_xml(GLOW_XML)
            for fn in (lambda: E.add_effect(c2, cat, "Enemy", "glowtest"),
                       lambda: E.set_container(c2, "Enemy", ["Floor"]),
                       lambda: E.set_global(c2, "Hero", True)):
                st = proj.begin_edit()
                fn()
                proj.end_edit(st)
            build = Compiler(proj, cat).compile()
            pm = build.data["project"]
            enemy = next(t for t in pm[3] if t[0] == "Enemy")
            self.assertEqual(enemy[12], [["glowtest", "Glowtest"]])
            self.assertTrue(next(t for t in pm[3] if t[0] == "Hero")[9])
            ti = [t[0] for t in pm[3]].index("Enemy")
            insts = [i for lay in pm[5] for layer in lay[6] for i in layer[14] if i[1] == ti]
            self.assertTrue(insts)
            self.assertEqual(insts[0][0][12], [[0.25, 3.0]])     # defaults (percent as 0-1)
            uid = str(insts[0][2])
            st = proj.begin_edit()
            E.set_effect_param(c2, cat, "Enemy", "Glowtest", "intensity", 0.9, uid)
            E.add_effect(c2, cat, ("layer", c2.layouts()[0].name, c2.layouts()[0].el.find("layers")[0].get("name")),
                         "glowtest", "Wash")
            E.add_effect(c2, cat, ("layout", c2.layouts()[0].name), "glowtest")
            E.set_effect_param(c2, cat, ("layout", c2.layouts()[0].name), "Glowtest", "radius", 9)
            proj.end_edit(st)
            pm = Compiler(proj, cat).compile().data["project"]
            insts = {str(i[2]): i for lay in pm[5] for layer in lay[6] for i in layer[14]}
            self.assertEqual(insts[uid][0][12], [[0.9, 3.0]])
            self.assertEqual(pm[5][0][6][0][15], [["glowtest", "Wash", [0.25, 3.0]]])
            self.assertEqual(pm[5][0][8], [["glowtest", "Glowtest", [0.25, 9.0]]])

            proj.save()
            Compiler(Project.open(tmp / "e.capx"), CAT).compile()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_compile_layer_effects_of_real_project(self):
        f = C2 / "examples" / "WebGL shader 'old TV' effect.capx"
        if not f.is_file():
            self.skipTest("example not available")
        from linstruct.build.compiler import Compiler
        from linstruct.model.project import Project
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(f, Path(d) / "e.capx")
            pm = Compiler(Project.open(Path(d) / "e.capx"), CAT).compile().data["project"]
            fx = [e for lay in pm[5] for ly in lay[6] for e in ly[15]]
            self.assertEqual([e[0] for e in fx], ["grayscale", "pixellate", "noise", "blurhorizontal", "bulge"])
            self.assertEqual(fx[0][2], [0.7])
            self.assertEqual(fx[4][2], [0.7, 0.2])            # radius, scale (sorted when no definition)


if __name__ == "__main__":
    unittest.main()
