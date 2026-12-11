import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from linstruct.model import xmlio  # noqa: E402
from linstruct.model.c2 import C2Project  # noqa: E402
from linstruct.model.project import Project  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "sample.capx"


def setUpModule():
    if not FIXTURE.exists():
        sys.path.insert(0, str(ROOT / "tests"))
        import make_fixture
        make_fixture.build(FIXTURE)
SAMPLES = sorted((ROOT / "samples").glob("**/*.capx")) if (ROOT / "samples").is_dir() else []


def zip_entries(p: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(p) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


class RoundTrip(unittest.TestCase):
    def setUp(self):
        if not FIXTURE.exists():
            sys.path.insert(0, str(ROOT / "tests"))
            import make_fixture
            make_fixture.build(FIXTURE)
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def projects(self):
        return [FIXTURE] + SAMPLES

    def test_unmodified_save_is_identical(self):
        for src in self.projects():
            with self.subTest(project=src.name):
                p = Project.open(src)
                out = p.save(self.tmp / src.name)
                self.assertEqual(zip_entries(src), zip_entries(out))

    def test_serializer_reproduces_c2_style(self):
        """Re-serializing every XML file must give back C2's exact bytes."""
        for src in self.projects():
            p = Project.open(src)
            for rel, data in p.files.items():
                if not (rel.endswith(".xml") or rel.endswith(".caproj")):
                    continue
                with self.subTest(project=src.name, file=rel):
                    nl, bom = xmlio.detect_style(data)
                    again = xmlio.serialize(xmlio.parse(data), nl, bom)
                    self.assertEqual(data.decode("utf-8"), again.decode("utf-8"))

    def test_edit_changes_only_that_file(self):
        p = Project.open(FIXTURE)
        c2 = C2Project(p)
        lay = c2.layouts()[0]
        inst = next(lay.all_instances())
        inst.set_world("x", 123.5)
        out = p.save(self.tmp / "edited.capx")
        before, after = zip_entries(FIXTURE), zip_entries(out)
        changed = {k for k in before if before[k] != after.get(k)}
        self.assertEqual(changed, {"Layouts\\Menu Page.xml"})
        p2 = Project.open(out)
        inst2 = next(C2Project(p2).layouts()[0].all_instances())
        self.assertEqual(inst2.world("x"), 123.5)
        self.assertIn(b"<x>123.5</x>", after["Layouts\\Menu Page.xml"])

    def test_save_keeps_backup(self):
        dst = self.tmp / "p.capx"
        shutil.copy(FIXTURE, dst)
        p = Project.open(dst)
        next(C2Project(p).layouts()[0].all_instances()).set_world("y", 1)
        p.save()
        self.assertTrue((self.tmp / "p.capx.bak").exists())
        self.assertEqual(zip_entries(self.tmp / "p.capx.bak"), zip_entries(FIXTURE))

    def test_folder_project_roundtrip(self):
        p = Project.open(FIXTURE)
        out = p.save(self.tmp / "folder" / p.caproj_name)
        self.assertTrue((self.tmp / "folder" / "Layouts" / "Menu Page.xml").exists())
        p2 = Project.open(out)
        back = p2.save(self.tmp / "back.capx")
        a = {k.replace("\\", "/"): v for k, v in zip_entries(FIXTURE).items()}
        b = {k.replace("\\", "/"): v for k, v in zip_entries(back).items()}
        self.assertEqual(a, b)


class Model(unittest.TestCase):
    def test_index(self):
        c2 = C2Project(Project.open(FIXTURE))
        self.assertEqual(c2.name, "Sway or Beat It")
        self.assertEqual(c2.window_size, (1920, 1080))
        self.assertEqual([t.name for t in c2.object_types()], ["StartButton", "Function", "Mouse"])
        st = c2.object_type("StartButton")
        self.assertEqual(st.folder_path, ("Menu Page", "Buttons"))
        self.assertEqual([a.name for a in st.animations()], ["Idle", "Hover", "Clicked"])
        self.assertIsNotNone(st.preview_image())
        self.assertEqual(c2.families()[0].members, ["StartButton"])
        self.assertEqual([l.name for l in c2.layouts()], ["Menu Page"])
        self.assertEqual([e.name for e in c2.event_sheets()], ["Menu Page", "Button Functions"])
        self.assertEqual(c2.next_uid(), 4)


if __name__ == "__main__":
    unittest.main()
