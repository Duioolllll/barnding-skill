"""Offline contract checks, not scores for real models."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from brand_counterproof import competition as c


class CompetitionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.report = self.root / "r.json"
        self.board = self.root / "b.html"
        self.config = c._fixture_config()

    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            c.main([str(v) for v in args])
        return out.getvalue()

    def test_offline_cli_board_scores_and_no_clobber(self):
        argv = ["--fixture", "--out", self.report, "--board", self.board]
        self.run_cli(*argv)
        r = json.loads(self.report.read_text(encoding="utf-8"))
        if os.name == "posix":
            self.assertEqual(self.report.stat().st_mode & 0o077, 0)
            self.assertEqual(self.board.stat().st_mode & 0o077, 0)
        self.assertEqual("offline-fixture-not-ai", r["mode"])
        self.assertFalse(r["model_identity_verified"])
        self.assertEqual(["fixture-design-1"], r["leaders"])
        self.assertEqual([70, 50], [a["mean_score"] for a in r["leaderboard"]])
        self.assertEqual([17, 29], [a["seed"] for a in r["cases"]])
        for entry in r["leaderboard"]:
            self.assertEqual(10, entry["mean_jury_sd"])
            self.assertGreater(entry["mean_ms"], 0)
            self.assertGreater(entry["mean_response_bytes"], 0)
        board = self.board.read_text(encoding="utf-8")
        self.assertIn("default-src 'none'", board)
        self.assertNotIn("fixture-design", board)
        self.assertNotIn("fixture-judge", board)
        self.assertEqual(board.count("<polyline"), 4)
        with self.assertRaises(SystemExit):
            self.run_cli(*argv)
        self.assertEqual(board, self.board.read_text(encoding="utf-8"))

    def test_custom_adapter_locked_copy_paired_tasks_and_escaping(self):
        # The "external" adapters are our own Python test workers, not provider calls.
        copy = '<script>alert("반증")</script>'
        self.config["tasks"]["second"] = {"brief": "Test a second audience.", "headline": copy}
        path = self.root / "operators.json"
        path.write_text(json.dumps(self.config), encoding="utf-8")
        with patch.object(c, "invoke") as command:
            plan = json.loads(self.run_cli("--config", path, "--plan"))
            self.assertEqual((4, 8, 8), (plan["paired_cases"], plan["designer_calls"], plan["judge_calls"]))
            with self.assertRaises(SystemExit):
                self.run_cli("--config", path, "--out", self.report)
            with self.assertRaises(SystemExit):
                self.run_cli("--config", path, "--allow", "--out", self.report)
            command.assert_not_called()
        self.run_cli("--config", path, "--allow-exec", "--out", self.report, "--board", self.board)
        board = self.board.read_text(encoding="utf-8")
        self.assertNotIn("<script>", board)
        self.assertIn("&lt;script&gt;", board)
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual([4, 4], [row["cases"] for row in data["leaderboard"]])
        for case in data["cases"]:
            self.assertEqual(2, len(case["evaluations"]))
            if case["task"] == "second":
                self.assertTrue(all(v["design"]["headline"] == copy for v in case["proposals"].values()))

    def test_blinding_no_producer_transcript_and_stable_order(self):
        with patch.object(c, "invoke", wraps=c.invoke) as command:
            first = c._run(self.config, 10, "test")
            self.assertEqual(8, command.call_count)
            for call in command.call_args_list:
                agent, body, _ = call.args
                if body["role"] == "designer":
                    self.assertNotIn("candidates", body)
                else:
                    self.assertEqual({"C1", "C2"}, set(body["candidates"]))
                    self.assertNotIn("fixture-design", json.dumps(body))
                    self.assertNotIn("fixture-judge", json.dumps(body))
                    self.assertNotIn("elapsed_ms", json.dumps(body))
                    self.assertEqual(set(c.FIELDS), set(body["candidates"]["C1"]))
        self.config["designers"].reverse()
        second = c._run(self.config, 10, "test")
        keys = lambda result: [x["key"] for case in result["cases"] for x in case["evaluations"]]
        self.assertEqual(keys(first), keys(second))
        self.assertNotEqual(keys(first)[0], keys(first)[1])

    def test_no_identity_overlap_duplicate_seed_or_shell_string(self):
        self.config["judges"][0]["model"] = "Fixture-Design-1"
        with self.assertRaises(ValueError):
            c.validate(self.config)
        self.config = c._fixture_config()
        self.config["seeds"] = [3, 3]
        with self.assertRaises(ValueError):
            c.validate(self.config)
        self.config["seeds"] = [3]
        self.config["designers"][0]["argv"] = "echo bad"
        with self.assertRaises(ValueError):
            c.validate(self.config)

    def test_reject_malformed_or_partial_results(self):
        design = dict(headline="ok", layout="ok", device="ok", composition="split",
                      stroke=[[0, 0], [0, 10], [100, 100]], background="#ffffff",
                      foreground="#000000", accent="#ababab")
        self.assertEqual(21, c.check_design(design, []))
        for change in ({"device": "by AGENT-123."}, {"stroke": [[1, 2]]},
                       {"composition": "bad"}, {"accent": "url(foo)"}, {"transcript": "bad"}):
            with self.assertRaises(ValueError):
                c.check_design(dict(design, **change), ["agent-123"])
        with self.assertRaises(ValueError):
            c._json('{"dup": true, "dup": false}')
        for score in (True, 5, -1, 0.2, "4"):
            with self.assertRaises(ValueError):
                c.check_ballot({"C1": {"reason": "ok", "scores": dict.fromkeys(c.RUBRIC, score)}}, ["C1"])
        with self.assertRaises(ValueError):
            c.check_ballot({}, ["C1", "C2"])

    def test_adapter_timeouts_failure_and_isolated_environment(self):
        def execute(code, timeout=5):
            return c.invoke({"model": "local", "argv": [sys.executable, "-I", "-S", "-c", code]},
                            {"role": "designer"}, timeout)

        with self.assertRaisesRegex(ValueError, "timed out"):
            execute("import time; time.sleep(10)", .1)
        with self.assertRaisesRegex(ValueError, "adapter failed"):
            execute("raise SystemExit(17)")
        with self.assertRaisesRegex(ValueError, "different model"):
            execute("""print('{"model":"some-other","result":{}}')""")
        with self.assertRaisesRegex(ValueError, "exceeds"):
            execute("print('x'*140000)")
        with patch.dict(os.environ, {"PRIVATE_TEST_SECRET": "sensitive"}):
            result, meta = execute(
                "import json,os; print(json.dumps(dict(model='local',"
                "result=dict(secret=os.getenv('PRIVATE_TEST_SECRET'),cwd=os.getcwd()))))")
        self.assertIsNone(result["secret"])
        self.assertFalse(Path(result["cwd"]).exists())
        self.assertNotIn("argv", meta)


if __name__ == "__main__":
    unittest.main()
