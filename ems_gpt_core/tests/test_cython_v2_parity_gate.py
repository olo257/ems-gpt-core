import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

PATH = Path(__file__).resolve().parents[2] / "experimental/cython_v2/check_parity_report.py"
SPEC = importlib.util.spec_from_file_location("parity_gate", PATH)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class ParityGateTests(unittest.TestCase):
    def test_complete_and_invalid_reports(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            revision = "a" * 40
            metric = dict(cpu_s=1, wall_s=1, peak_rss_kib=1, baseline_rss_kib=1,
                          increment_peak_kib=0, economics={"errors": []})
            for offset in gate.OFFSETS:
                folder = root / f"cython-v2-arm64-{offset}"
                folder.mkdir()
                data = dict(revision=revision, architecture="aarch64", python="3.13.1",
                            baseline=gate.BASELINE,
                            results=[dict(case=name, exact={l:True for l in gate.LABELS},
                                          metrics={l:metric for l in gate.LABELS})
                                     for name in gate.CASES[offset:offset+18]],
                            summary={l:dict(count=18, exact=18) for l in gate.LABELS})
                (folder / f"arm64-{offset}.json").write_text(json.dumps(data))
            gate.verify(root, revision)
            path = root / "cython-v2-arm64-90/arm64-90.json"
            original = json.loads(path.read_text())
            for mutation in ("missing", "duplicate", "revision", "parity", "summary", "audit"):
                data = copy.deepcopy(original)
                if mutation == "missing": data["results"].pop()
                if mutation == "duplicate": data["results"][0] = data["results"][1]
                if mutation == "revision": data["revision"] = "b" * 40
                if mutation == "parity": data["results"][0]["exact"]["python"] = False
                if mutation == "summary": del data["summary"]
                if mutation == "audit": data["results"][0]["metrics"]["python"]["economics"]["errors"] = ["SOC"]
                path.write_text(json.dumps(data))
                with self.assertRaises((ValueError, KeyError)):
                    gate.verify(root, revision)
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                gate.verify(root, revision)
