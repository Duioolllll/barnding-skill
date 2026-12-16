import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from brand_counterproof import evidence


def item(key="core", version=1, pins=None, proof="proof/report.json"):
    return {"id": key, "version": version, "path": key + ".txt",
            "depends_on": pins or {}, "evidence": [] if proof is None else [proof]}


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "artifacts"
        self.root.mkdir()
        self.plan = self.root.parent / "plan.json"
        self.registry = self.root / "registry.json"
        self.report = self.root / "proof/report.json"
        self.report.parent.mkdir()
        self.report.write_bytes(b'{"checks":[]}')
        for key in ("core", "css", "web", "ad"):
            (self.root / f"{key}.txt").write_text(key, encoding="utf-8")

    def register(self, *rows):
        self.plan.write_text(json.dumps({"assets": list(rows)}), encoding="utf-8")
        return evidence.adopt(self.plan, self.registry)

    def verify(self, release=True, **kwargs):
        return evidence.verify(self.registry, release=release, **kwargs)

    def command(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = evidence.main(list(map(str, args)))
        return code, json.loads(output.getvalue())

    def test_adopt_cli_pins_exact_bytes_and_detects_later_changes(self):
        self.plan.write_text(json.dumps({"assets": [item()]}))
        rc, data = self.command("adopt", self.plan, "--registry", self.registry)
        self.assertEqual((rc, data["adopted"]), (0, {"core": 1}))
        snapshot = self.registry.read_bytes()
        saved = json.loads(snapshot)["assets"][0]
        self.assertEqual(saved["sha256"], hashlib.sha256(b"core").hexdigest())
        self.assertEqual(saved["evidence"][0]["sha256"],
                         hashlib.sha256(self.report.read_bytes()).hexdigest())
        self.assertEqual(self.command("verify", self.registry, "--release")[0], 0)
        self.report.write_text("altered")
        rc, result = self.command("verify", self.registry)
        self.assertEqual((rc, result["stale"]), (1, ["core"]))
        self.assertIn("SHA-256 mismatch: proof/report.json", result["issues"]["core"])
        self.assertEqual(snapshot, self.registry.read_bytes())
        self.report.unlink()
        self.assertIn("missing: proof/report.json", self.verify()["issues"]["core"])

    def test_partial_version_updates_and_repinning(self):
        self.register(item("web", pins={"css": 1}), item("css", pins={"core": 1}), item(), item("ad"))
        self.assertTrue(self.verify()["ok"])
        self.register(item(version=2))
        self.assertEqual(self.verify()["stale"], ["css", "web"])
        self.register(item("css", 2, {"core": 2}))
        self.assertEqual(self.verify()["stale"], ["web"])
        self.register(item("web", 2, {"css": 2}))
        self.assertTrue(self.verify()["ok"])
        self.assertEqual(len(json.loads(self.registry.read_bytes())["assets"]), 7)

    def test_what_if_projection_and_asset_drift(self):
        self.register(item("css", pins={"core": 1}), item(), item("ad"))
        code, projected = self.command("stale", self.registry, "--changed", "core")
        self.assertEqual((code, projected["stale"]), (1, ["core", "css"]))
        self.assertEqual(self.command("stale", self.registry, "--changed", "unknown")[0], 2)
        self.assertTrue(self.verify()["ok"])
        (self.root / "core.txt").write_bytes(b"edit")
        self.assertEqual(self.verify()["stale"], ["core", "css"])
        (self.root / "core.txt").unlink()
        self.assertEqual(self.verify()["issues"]["css"], ["stale dependency: core"])

    def test_release_requires_proof_and_propagates_failure(self):
        self.register(item(proof=None), item("ad", pins={"core": 1}))
        self.assertTrue(self.verify(release=False)["ok"])
        self.assertEqual(self.verify()["stale"], ["ad", "core"])

    def test_no_rebaseline_or_partial_write_on_error(self):
        self.register(item(version=2))
        snapshot = self.registry.read_bytes()
        for bad in (item(version=2), item(), item("web", 1, {"core": 1}),
                    item("css", pins={"not-real": 42}), item("css", proof="missing.txt")):
            with self.subTest(bad=bad), self.assertRaises((ValueError, FileNotFoundError)):
                self.register(item("ad"), bad)
            self.assertEqual(self.registry.read_bytes(), snapshot)

    def test_no_cycles_or_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.register(item(pins={"ad": 1}), item("ad", pins={"core": 1}))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.register(item(), item(version=2))
        self.register(item(), item("ad", pins={"core": 1}))
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.register(item(version=2, pins={"ad": 1}))

    def test_invalid_manifests(self):
        malformed = [
            '{"assets":[]}', '{"assets":null}', '{"assets":[{}]}',
            '{"assets":[{}],"assets":[{}]}', '{"schema":1,"assets":[]}',
        ]
        for value in malformed:
            self.plan.write_text(value)
            self.assertEqual(self.command("adopt", self.plan, "--registry", self.registry)[0], 2)
        for bad in (item(version=True), item(version=0), item(pins={"core": 1}),
                    item(pins={"css": "latest"}), {**item(), "extra": 0}, item(proof="core.txt")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.register(bad)
        self.register(item())
        db = json.loads(self.registry.read_bytes())
        db["assets"][0]["sha256"] = "123"
        self.registry.write_text(json.dumps(db))
        self.assertEqual(self.command("verify", self.registry, "--release")[0], 2)

    def test_unsafe_paths_and_wrong_file_types(self):
        (self.root / "empty.txt").touch()
        (self.root / "copy.txt").write_bytes(b"core")
        for p in ("../plan.json", "proof/../../plan.json", "./core.txt", "/etc/hosts",
                  "C:/tmp/d.txt", "a\\b", "//share/file", "p:N", "con.txt", "proof/",
                  "proof", "empty.txt", "copy.txt", "registry.json", "registry.json.lock"):
            with self.subTest(p=p), self.assertRaises(ValueError):
                self.register(item(proof=p))
        self.assertFalse(self.registry.exists())

    def test_reject_path_escape_in_edited_registry_even_with_correct_hash(self):
        self.register(item())
        saved = json.loads(self.registry.read_bytes())
        (self.root.parent / "outside.json").write_bytes(self.report.read_bytes())
        saved["assets"][0]["evidence"][0]["path"] = "../outside.json"
        self.registry.write_text(json.dumps(saved))
        self.assertEqual(self.command("verify", self.registry, "--release")[0], 2)

    def test_large_asset_all_chunks_and_latest_version_only(self):
        source = self.root / "core.txt"
        source.write_bytes(b"a" * (1024 * 1024) + b"b")
        self.register(item())
        source.write_bytes(b"a" * (1024 * 1024) + b"c")
        self.assertFalse(self.verify()["ok"])
        self.register(item(version=2))
        self.assertTrue(self.verify()["ok"])

    def test_links_to_matching_bytes_do_not_pass(self):
        self.register(item())
        outside = self.root.parent / "original"
        outside.mkdir()
        target = outside / self.report.name
        self.report.rename(target)
        try:
            self.report.symlink_to(target)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertFalse(self.verify()["ok"])
        with self.assertRaises(ValueError):
            self.register(item(version=2))
        self.report.unlink()
        self.report.parent.rmdir()
        self.report.parent.symlink_to(outside, target_is_directory=True)
        self.assertFalse(self.verify()["ok"])
        with self.assertRaises(ValueError):
            self.register(item(version=2))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX only")
    def test_fifo_is_rejected_before_read(self):
        self.register(item())
        self.report.unlink()
        os.mkfifo(self.report)
        self.assertFalse(self.verify()["ok"])

    def test_writer_lock_preserved(self):
        lock = self.registry.with_name(self.registry.name + ".lock")
        lock.touch()
        with self.assertRaises(FileExistsError):
            self.register(item())
        self.assertTrue(lock.exists())


if __name__ == "__main__":
    unittest.main()
