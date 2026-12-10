import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from linstruct.model.aces import Catalog, describe, parse_edittime  # noqa: E402

# Shaped like a C2 SDK edittime.js (comments, flags with |, concatenated strings)
MOUSE = r'''
function GetPluginSettings()
{
	return {
		"name":			"Mouse",
		"id":			"Mouse",
		"version":		"1.0",
		"description":	"Retrieve information about the mouse input.",
		"author":		"Scirra",
		"category":		"Input",
		"type":			"object",			// not in layout
		"flags":		pf_singleglobal
	};
};

////////////////////////////////////////
// Conditions
AddComboParamOption("Left");
AddComboParamOption("Middle");
AddComboParamOption("Right");
AddComboParam("Mouse button", "Select the mouse button to check for.");
AddComboParamOption("Clicked");
AddComboParamOption("Double-clicked");
AddComboParam("Click type", "Select whether to check for a single or double click.");
AddCondition(0,	cf_trigger, "On click", "Mouse", "On {0} button {1}", "Triggered when a mouse button is clicked.", "OnClick");

AddComboParamOption("Left");
AddComboParamOption("Middle");
AddComboParamOption("Right");
AddComboParam("Mouse button", "Select the mouse button to check for.");
AddComboParamOption("Clicked");
AddComboParamOption("Double-clicked");
AddComboParam("Click type", "Select whether to check for a single or double click.");
AddObjectParam("Object clicked", "Choose the object to check for being clicked.");
AddCondition(6, cf_trigger, "On object clicked", "Mouse", "On {0} button {1} on {2}", "Triggered " + "when an object is clicked.", "OnObjectClicked");

AddObjectParam("Object", "Choose the object to check if the mouse cursor is over.");
AddCondition(2, cf_none, "Cursor is over object", "Cursor", "Cursor is over {0}", "Check if the mouse cursor is over an object.", "IsOverObject");

AddCmpParam("Comparison", "How to compare.");
AddNumberParam("Value", "Value to compare to.");
AddCondition(9, cf_none, "Compare X", "Cursor", "{my} X {0} {1}", "Compare the cursor X.", "CompareX");

AddExpression(0, ef_return_number | ef_variadic_parameters, "Get mouse X", "Cursor", "X", "Get the mouse cursor X.");

ACESDone();
AddCondition(99, cf_none, "after done", "x", "x", "x", "x");
'''


class Aces(unittest.TestCase):
    def test_parse(self):
        a = parse_edittime(MOUSE, "plugin")
        self.assertEqual(a.id, "Mouse")
        self.assertEqual(a.settings["category"], "Input")
        self.assertEqual(sorted(a.conditions), [0, 2, 6, 9])          # 99 is after ACESDone
        c = a.conditions[6]
        self.assertEqual(c.list_name, "On object clicked")
        self.assertEqual([p.kind for p in c.params], ["combo", "combo", "object"])
        self.assertEqual(c.params[0].options, ["Left", "Middle", "Right"])
        self.assertEqual(c.desc, "Triggered when an object is clicked.")
        self.assertEqual(a.expressions[0].list_name, "Get mouse X")
        self.assertEqual(describe(c, "Mouse", ["0", "1", "Buttons"], "x"), "On Left button Double-clicked on Buttons")
        self.assertEqual(describe(a.conditions[9], "Mouse", ["4", "100"], "x"), "Mouse X > 100")

    def test_catalog(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "exporters" / "html5" / "plugins" / "mouse"
            p.mkdir(parents=True)
            (p / "edittime.js").write_text(MOUSE)
            cat = Catalog.load(d)
            self.assertIn("Mouse", cat.plugins)
            self.assertTrue(cat)


if __name__ == "__main__":
    unittest.main()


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
