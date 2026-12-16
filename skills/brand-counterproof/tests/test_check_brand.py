"""Offline integration tests. The passing record below is synthetic test data only."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/check_brand.py"


def passing_fixture():
    # Test structure, not a real brand or a claim of real-world tests.
    return {
        "brand": "QA Fixture",
        "promise": {"text": "sample", "status": "supported", "evidence": ["test record A"]},
        "anchor": {"visual": "A-B", "voice": "verb first"},
        "flex": ["paper size"], "forbidden": ["watermark"],
        "proofs": {key: {"status": "pass", "evidence": f"unit fixture {key}"}
                   for key in ("no_logo", "swap", "resize", "reduced_motion")},
        "assets": [{"name": "shape", "source": "fixture A", "credit": "test", "rights": "original"}],
        "contrast": [{"theme": "light", "foreground": "#000000", "background": "#FFFFFF"},
                     {"theme": "dark", "foreground": "#FFFFFF", "background": "#000000"}]
    }


class ContractTest(unittest.TestCase):
    def invoke(self, body, code, release=True):
        if not isinstance(body, str):
            body = json.dumps(body, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "브랜드 계약.json"
            path.write_text(body, encoding="utf-8")
            args = [sys.executable, str(CLI), str(path)]
            if release:
                args.append("--release")
            result = subprocess.run(args, capture_output=True, text=True, timeout=10, cwd=directory)
            self.assertEqual(result.returncode, code, result.stderr + result.stdout)
            self.assertEqual(path.read_text(encoding="utf-8"), body)
            self.assertEqual(list(Path(directory).iterdir()), [path])
            doc = json.loads(result.stdout or result.stderr)
            self.assertEqual(doc["status"] == "invalid", code == 2)
            return doc

    def test_draft_does_not_approve_release(self):
        sample = passing_fixture()
        sample["proofs"]["no_logo"]["status"] = "pending"
        draft = self.invoke(sample, 0, release=False)
        self.assertEqual(draft["status"], "hold")
        self.assertEqual(draft["status"], self.invoke(sample, 1)["status"])
        self.assertTrue(any("proofs.no_logo" in issue for issue in draft["blockers"]))

    def test_complete_record_with_both_themes(self):
        result = self.invoke(passing_fixture(), 0)
        self.assertEqual(result["status"], "record_complete")
        self.assertEqual([p["ratio"] for p in result["contrast"]], [21, 21])
        self.assertEqual(result["blockers"], [])

    def test_static_exception_is_limited_to_motion(self):
        data = passing_fixture()
        data["contrast"].pop()
        data["proofs"]["reduced_motion"] = {"status": "na", "evidence": "Print only"}
        self.invoke(data, 0)
        data["proofs"]["no_logo"] = data["proofs"]["reduced_motion"]
        self.invoke(data, 2)

    def test_critical_proofs_fail_closed(self):
        for key in ("no_logo", "swap", "resize", "reduced_motion"):
            with self.subTest(key=key):
                data = passing_fixture()
                del data["proofs"][key]
                self.assertIn(key, self.invoke(data, 1)["blockers"][0])
        data = passing_fixture()
        data["proofs"]["swap"]["status"] = "fail"
        self.invoke(data, 1)
        data["proofs"]["resize"]["evidence"] = "  \u200b "
        self.invoke(data, 2)

    def test_evidence_and_asset_requirements(self):
        data = passing_fixture()
        data["claims"] = [copy.deepcopy(data["promise"])]
        data["claims"][0]["status"] = "rejected"
        data["promise"]["evidence"] = []
        data["assets"][0]["rights"] = "unverified"
        result = self.invoke(data, 1)
        for part in ("promise", "claims[0]", "assets[0]"):
            self.assertTrue(any(part in issue for issue in result["blockers"]))
        data["assets"][0]["credit"] = ""
        self.invoke(data, 2)

    def test_unrounded_contrast_and_invalid_alpha(self):
        data = passing_fixture()
        data["contrast"][0]["foreground"] = "#5c7b8c"
        result = self.invoke(data, 1)
        ratio = result["contrast"][0]["ratio"]
        self.assertAlmostEqual(ratio, 4.49974056, places=7)
        self.assertFalse(result["contrast"][0]["meets_4_5"])
        data["contrast"][0]["foreground"] = "#5c7b8c80"
        self.invoke(data, 2)

    def test_conflicting_rules_and_malformed_inputs(self):
        data = passing_fixture()
        data["flex"] = ["  Ａ-B  "]
        self.assertTrue(any("anchor.visual" in issue for issue in self.invoke(data, 2)["errors"]))
        for doc in ('{"status":0,"status":1}', '{"x":NaN}', '{', 'null', '{}', '[]'):
            with self.subTest(doc=doc):
                self.invoke(doc, 2)
        data = passing_fixture()
        data["proofs"]["swap"]["status"] = []
        data["promise"]["evidence"] = [None, {}]
        data["assets"] = [True]
        data["contrast"] = [None]
        self.invoke(data, 2)


if __name__ == "__main__":
    unittest.main()
