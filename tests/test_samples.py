"""Tests against real Construct 2 projects placed in samples/ (git-ignored).

Skipped when there are none. Every project is opened in the real window, every
layout and event sheet is opened, every visible instance selected, then a few
edits are made, saved, re-opened, undone, and compared byte for byte.
"""
import os
import shutil
import sys
import tempfile
import traceback
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))

SAMPLES = sorted((ROOT / "samples").glob("**/*.capx")) if (ROOT / "samples").is_dir() else []

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


def entries(p):
    with zipfile.ZipFile(p) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


@unittest.skipIf(not SAMPLES or QApplication is None, "no samples/*.capx or no PySide6")
class Samples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setOrganizationName("LinstructTest")
        cls.app.setApplicationName("LinstructTest")

    def pump(self, n=3):
        for _ in range(n):
            self.app.processEvents()

    def test_open_everything_edit_save_undo(self):
        from linstruct.ui.main_window import MainWindow
        for src in SAMPLES:
            with self.subTest(project=src.name), tempfile.TemporaryDirectory() as d:
                errors = []
                old_hook = sys.excepthook
                sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
                try:
                    work = Path(d) / src.name
                    shutil.copy(src, work)
                    w = MainWindow()
                    w.resize(1400, 860)
                    w.show()
                    w.open_path(str(work))
                    self.pump()
                    c2 = w.ctx.c2
                    for lay in c2.layouts():
                        w.open_layout(lay)
                        self.pump()
                        v = w.current_layout_view()
                        self.assertIsNotNone(v, lay.name)
                        for it in list(v.items_by_uid.values()):
                            v.scene_.clearSelection()
                            it.setSelected(True)
                            self.pump(1)
                    for es in c2.event_sheets():
                        w.open_sheet(es)
                        self.pump()
                    self.assertTrue(w.ctx.undo.isClean())
                    # edits: move one instance per layout, disable the first event of each sheet
                    for lay in c2.layouts():
                        w.open_layout(lay)
                        self.pump()
                        v = w.current_layout_view()
                        movable = [it for it in v.items_by_uid.values() if it.flags() & it.GraphicsItemFlag.ItemIsMovable]
                        if movable:
                            v.commit_world(movable[0], {"x": movable[0].inst.world("x") + 7}, "Move")
                            self.pump()
                    from linstruct.ui import event_view as ev
                    for es in c2.event_sheets():
                        b = next(es.el.iter("event-block"), None)
                        if b is not None:
                            w.ctx.undo.push(ev.SetAttr(w.ctx, es.rel, b, "disabled", None if b.get("disabled") else "1"))
                    self.pump()
                    self.assertTrue(w.save())
                    with zipfile.ZipFile(work) as z:
                        self.assertIsNone(z.testzip())
                    before, after = entries(src), entries(work)
                    self.assertEqual(set(before), set(after))
                    changed = {k for k in before if before[k] != after[k]}
                    self.assertTrue(changed and all(k.startswith(("Layouts\\", "Event sheets\\")) for k in changed), changed)
                    w2 = MainWindow()
                    w2.open_path(str(work))
                    self.assertEqual(len(w2.ctx.c2.layouts()), len(c2.layouts()))
                    w2.ctx.undo.setClean()
                    w2.close()
                    while w.ctx.undo.canUndo():
                        w.ctx.undo.undo()
                    self.pump()
                    out = Path(d) / "undone.capx"
                    w.ctx.proj.save(out)
                    self.assertEqual(entries(src), entries(out))
                    w.ctx.undo.setClean()
                    w.close()
                    self.pump()
                finally:
                    sys.excepthook = old_hook
                self.assertEqual(errors, [], "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
