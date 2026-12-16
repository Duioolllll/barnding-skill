"""End-to-end offline checks. All project data is temporary."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IntegrationTests(unittest.TestCase):
    def cli(self, *args, code=0):
        p = subprocess.run(
            [sys.executable, "-m", "brand_counterproof", *map(str, args)],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout

    def test_dispatch_allowlist(self):
        self.assertIn("competition", self.cli("--help"))
        self.cli("not-a-module", code=2)

    def test_token_release_then_drift_and_missing_evidence(self):
        with TemporaryDirectory() as location:
            root = Path(location)
            brand, plan, registry = (root / n for n in ("brand.json", "plan.json", "ledger.json"))
            brand.write_text(json.dumps({"brand": "Unit", "palette": {"primary": "#3366CC"}}), encoding="utf-8")
            self.cli("tokens", brand, "--out", root, "--derive")
            contrast = root / "contrast.json"
            audit = json.loads(contrast.read_bytes())
            self.assertTrue(audit["pass"])
            self.assertTrue(audit["checks"])
            self.assertEqual(audit["inputSha256"], sha256(brand.read_bytes()).hexdigest())
            for name in ("tokens.json", "tokens.css"):
                self.assertEqual(audit["sha256"][name], sha256((root / name).read_bytes()).hexdigest())
            request = root / "request.json"
            request.write_text(json.dumps({"model": "gpt_image_2_6", "prompt": "Unit"}), encoding="utf-8")
            generation = json.loads(self.cli("higgsfield", "plan", request, "--tokens", root / "tokens.json"))
            self.assertTrue(generation["offline"])
            self.assertEqual(generation["tokens_sha256"], audit["sha256"]["tokens.json"])
            self.assertEqual(set(generation["palette"]), {"background", "accent", "text"})
            plan.write_text(json.dumps({"assets": [
                {"id": "tokens", "version": 1, "path": "tokens.json",
                 "depends_on": {}, "evidence": ["contrast.json"]},
                {"id": "css", "version": 1, "path": "tokens.css",
                 "depends_on": {"tokens": 1}, "evidence": ["contrast.json"]},
            ]}), encoding="utf-8")
            self.cli("evidence", "adopt", plan, "--registry", registry)
            verify = ("evidence", "verify", registry, "--release")
            self.assertTrue(json.loads(self.cli(*verify))["ok"])
            with (root / "tokens.json").open("ab") as file:
                file.write(b" ")
            report = json.loads(self.cli(*verify, code=1))
            self.assertEqual(set(report["stale"]), {"tokens", "css"})
            self.assertIn("SHA-256 mismatch", str(report["issues"]["tokens"]))
            self.assertIn("stale dependency", str(report["issues"]["css"]))
            contrast.rename(root / "contrast.held")
            report = json.loads(self.cli(*verify, code=1))
            self.assertIn("missing: contrast.json", str(report["issues"]["tokens"]))

    def test_source_index_integrity(self):
        folder = ROOT / "research"
        manifest = folder / "SOURCE-MATRIX.tsv"
        summary = json.loads((folder / "source-summary.json").read_bytes())
        self.assertEqual(sha256(manifest.read_bytes()).hexdigest(), summary["manifest_sha256"])
        with manifest.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual(len(rows), summary["total"])
        self.assertGreaterEqual(len(rows), 100)
        for key in ("url", "id"):
            self.assertEqual(len({r[key] for r in rows}), len(rows))
        self.assertTrue(all(r["finding"].strip() and r["decision"].strip() for r in rows))
