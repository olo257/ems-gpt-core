import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "build"))
from check_planner_cython_v2 import check, MANIFEST, SOURCES


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in SOURCES:
            shutil.copyfile(CORE / name, self.root / name)
        self.manifest = self.root / "manifest.json"
        shutil.copyfile(MANIFEST, self.manifest)

    def verify(self, generator=lambda: "pass"):
        return check(self.root, self.manifest, generator)

    def change_manifest(self, **updates):
        data = json.loads(self.manifest.read_text())
        data.update(updates)
        self.manifest.write_text(json.dumps(data))

    def test_clean_real_generator(self):
        self.assertEqual(check(), [])

    def test_changed_sources_including_comment(self):
        for name in SOURCES:
            path = self.root / name
            original = path.read_bytes()
            path.write_bytes(original + b"\n# changed\n")
            errors = self.verify()
            self.assertTrue(any(f"SOURCE_CHANGED: {name}" in x for x in errors))
            self.assertIn("SOURCE_FINGERPRINT_MISMATCH", errors)
            path.write_bytes(original)

    def test_all_changed(self):
        for name in SOURCES:
            (self.root / name).write_bytes(b"# changed\n")
        self.assertEqual(sum(x.startswith("SOURCE_CHANGED:") for x in self.verify()), 3)

    def test_missing_source(self):
        (self.root / SOURCES[0]).unlink()
        self.assertTrue(any("SOURCE_INVALID" in x for x in self.verify()))

    def test_invalid_manifest(self):
        self.manifest.write_text("{")
        self.assertTrue(self.verify()[0].startswith("INVALID_MANIFEST"))

    def test_abi(self):
        self.change_manifest(abi=1)
        self.assertIn("ABI_MISMATCH", self.verify())

    def test_pin(self):
        self.change_manifest(source_sha256="0" * 64)
        self.assertIn("MANIFEST_PIN_MISMATCH", self.verify())

    def test_generator_failure(self):
        def fail():
            raise ValueError("baseline changed")
        self.assertTrue(self.verify(fail)[0].startswith("GENERATOR_FAILED"))

    def test_generated_syntax(self):
        self.assertTrue(self.verify(lambda: "def broken(")[0].startswith("GENERATOR_FAILED"))

    def test_source_syntax(self):
        (self.root / SOURCES[0]).write_bytes(b"def broken(")
        self.assertTrue(any("SOURCE_INVALID" in x for x in self.verify()))
