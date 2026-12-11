import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from linstruct.model.aces import Catalog, describe, parse_edittime  # noqa: E402

# An invented plugin, written for this test, in the shape of a Construct 2
# SDK edittime.js (comments, flags joined with |, concatenated strings).
LAMP = r'''
function GetPluginSettings()
{
	return {
		"name":			"Lamp",
		"id":			"TestLamp",
		"version":		"0.1",
		"description":	"A pretend lamp used by Linstruct's tests.",
		"author":		"linstruct",
		"category":		"Testing",
		"type":			"object",			// not in layout
		"flags":		pf_singleglobal
	};
};

////////////////////////////////////////
// Conditions
AddComboParamOption("Red");
AddComboParamOption("Green");
AddComboParamOption("Blue");
AddComboParam("Colour", "Which colour.");
AddComboParamOption("Lit");
AddComboParamOption("Flickering");
AddComboParam("State", "Which state.");
AddCondition(0,	cf_trigger, "On switched", "Lamp", "On {0} lamp {1}", "Fires when the lamp changes.", "OnSwitched");

AddComboParamOption("Red");
AddComboParamOption("Green");
AddComboParamOption("Blue");
AddComboParam("Colour", "Which colour.");
AddComboParamOption("Lit");
AddComboParamOption("Flickering");
AddComboParam("State", "Which state.");
AddObjectParam("Target", "The object it shines on.");
AddCondition(6, cf_trigger, "On shine at", "Lamp", "On {0} lamp {1} at {2}", "Fires " + "when the lamp shines at an object.", "OnShineAt");

AddObjectParam("Object", "The object to test.");
AddCondition(2, cf_none, "Is lighting object", "Light", "Is lighting {0}", "True while an object is lit.", "IsLighting");

AddCmpParam("Comparison", "How to compare.");
AddNumberParam("Value", "Value to compare to.");
AddCondition(9, cf_none, "Compare brightness", "Light", "{my} brightness {0} {1}", "Compare brightness.", "CompareBrightness");

AddExpression(0, ef_return_number | ef_variadic_parameters, "Get brightness", "Light", "Brightness", "Current brightness.");

ACESDone();
AddCondition(99, cf_none, "after done", "x", "x", "x", "x");
'''


class Aces(unittest.TestCase):
    def test_parse(self):
        a = parse_edittime(LAMP, "plugin")
        self.assertEqual(a.id, "TestLamp")
        self.assertEqual(a.settings["category"], "Testing")
        self.assertEqual(sorted(a.conditions), [0, 2, 6, 9])          # 99 is after ACESDone
        c = a.conditions[6]
        self.assertEqual(c.list_name, "On shine at")
        self.assertEqual([p.kind for p in c.params], ["combo", "combo", "object"])
        self.assertEqual(c.params[0].options, ["Red", "Green", "Blue"])
        self.assertEqual(c.desc, "Fires when the lamp shines at an object.")
        self.assertEqual(a.expressions[0].list_name, "Get brightness")
        self.assertEqual(describe(c, "Lamp", ["0", "1", "Moth"], "x"), "On Red lamp Flickering at Moth")
        self.assertEqual(describe(a.conditions[9], "Lamp", ["4", "100"], "x"), "Lamp brightness > 100")

    def test_catalog(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "exporters" / "html5" / "plugins" / "testlamp"
            p.mkdir(parents=True)
            (p / "edittime.js").write_text(LAMP)
            cat = Catalog.load(d)
            self.assertIn("TestLamp", cat.plugins)
            self.assertTrue(cat)


class Fonts(unittest.TestCase):
    def test_c2_font_spec(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not installed")
        QApplication.instance() or QApplication([])
        from linstruct.ui.layout_view import parse_c2_font
        f = parse_c2_font("Arial,-35,700,1")
        self.assertEqual((f.family(), f.pixelSize(), f.bold(), f.italic()), ("Arial", 35, True, True))
        f = parse_c2_font("Arial,-48,400,0")
        self.assertEqual((f.pixelSize(), f.bold(), f.italic()), (48, False, False))
        self.assertEqual(parse_c2_font("garbage").family(), "garbage")


class SystemText(unittest.TestCase):
    def test_templates(self):
        from linstruct.model.system_aces import generic_text, system_text
        self.assertEqual(system_text("condition", "Compare variable", ["typoPenalty", "4", "0"]), "typoPenalty > 0")
        self.assertEqual(system_text("action", "Set layer visible", ['"Pause Overlay"', "0"]), 'Set layer "Pause Overlay" invisible')
        self.assertEqual(system_text("action", "Add to", ["score", "1"]), "Add 1 to score")
        self.assertIsNone(system_text("action", "Add to", ["score"]))            # unexpected shape: raw
        self.assertIsNone(system_text("action", "Some future action", []))
        self.assertEqual(generic_text("Compare instance variable", [("Instance variable", "hp"), ("Comparison", "5"), ("Value", "3")]),
                         "Compare instance variable: hp ≥ 3")
        self.assertEqual(generic_text("Compare progress", [("Comparison", "4"), ("Value", "0")]), "Compare progress > 0")
        self.assertEqual(generic_text("Set animation", [("Animation", '"Idle"'), ("From", "1")]), 'Set animation: "Idle", 1')


if __name__ == "__main__":
    unittest.main()
