"""Offline tests: no Higgsfield account, credentials, calls, or real media needed."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from brand_counterproof import higgsfield as hf

JOB = "e01718ac-966b-41c6-bc7f-a04fa9d24a38"
URL = "https://cdn.higgsfield.ai/asset.png?signature=redacted_fixture"
COMPLETED = {"id": JOB, "status": "completed", "result_url": URL}
HEADER = b"\x89PNG\r\n\x1a\nHEADER-ONLY"


class Stream(io.BytesIO):
    status = 200
    headers = {}


def response(payload):
    return subprocess.CompletedProcess([], 0, json.dumps(payload).encode())


class HiggsfieldTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.request = self.root / "request.json"
        self.data = {"model": "gpt_image_2_6", "prompt": "private; $(example)",
                     "params": {"resolution": "2k", "aspect_ratio": "16:9"}}
        self.request.write_text(json.dumps(self.data), encoding="utf-8")
        self.info, self.prompt = hf.plan(self.request)
        self.approve = self.info["plan_sha256"]
        self.out = self.root / "renders"
        self.folder = self.out / self.approve
        self.run_args = ["run", str(self.request), "--approve", self.approve,
                         "--max-credits", "1.5", "--out", str(self.out)]
        self.get_args = ["recover", str(self.request), "--out", str(self.out), "--job-id", JOB]
        for attr, name in (("cli", "subprocess.run"), ("which", "shutil.which"),
                           ("opener", "urllib.request.build_opener")):
            mock = patch("brand_counterproof.higgsfield." + name)
            setattr(self, attr, mock.start())
            self.addCleanup(mock.stop)
        self.which.return_value = "/trusted/higgsfield"
        self.opener.return_value.open.return_value = Stream(HEADER)

    def invoke(self, args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(hf.main(args), expected, err.getvalue())
        for sensitive in (self.prompt, "redacted_fixture"):
            self.assertNotIn(sensitive, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue()) if not expected else err.getvalue()

    def test_offline_with_or_without_cli(self):
        self.which.return_value = None
        result = self.invoke(["plan", str(self.request)])
        self.assertTrue(result["offline"])
        self.assertFalse(result["cli_found"])
        self.assertEqual(result["plan_sha256"], self.approve)
        self.assertFalse(self.out.exists())
        self.invoke(self.run_args, 1)
        self.cli.assert_not_called()
        self.opener.assert_not_called()

    def test_tokens_change_plan_without_disclosing_document(self):
        token_file = self.root / "tokens.json"
        light = {k: {"$value": {"hex": "#22AA99"}} for k in ("accent", "background", "text")}
        token_file.write_text(json.dumps({"color": {"light": light}, "other": "private"}))
        info, prompt = hf.plan(self.request, token_file)
        self.assertNotEqual(info["plan_sha256"], self.approve)
        self.assertIn("#22AA99", prompt)
        self.assertNotIn("other", prompt)
        self.invoke(self.run_args + ["--tokens", str(token_file)], 1)
        self.cli.assert_not_called()

    def test_no_media_or_flag_injection(self):
        for bad in ({"model": "--image"}, {"prompt": "--wait"}, {"params": {"image": "x.png"}},
                    {"params": {"duration": True}}, {"params": {"prompt": "@x"}}, {"approval": True}):
            self.request.write_text(json.dumps({**self.data, **bad}))
            self.invoke(self.run_args, 1)
        self.request.write_text('{"model":"first","model":"second","prompt":"x"}')
        self.invoke(self.run_args, 1)
        self.cli.assert_not_called()

    def test_bad_approval_or_limit_stays_offline(self):
        self.invoke(self.run_args[:3] + ["bad"] + self.run_args[4:], 1)
        for value in ("-1", "NaN", "Infinity", "unlimited"):
            self.invoke(self.run_args[:5] + [value] + self.run_args[6:], 1)
        with self.assertRaises(ValueError):
            hf.produce(self.info, "changed", self.out, approve=self.approve, max_credits=2)
        self.cli.assert_not_called()

    def test_bad_quote_never_submits(self):
        for bad in ({"credits": "1.50001"}, {"credits": True}, {"cost": "NaN"}, {"cost": -1},
                    {"balance": 1}, {"credits": 0, "cost": 2}, {"cost": 1, "currency": "USD"},
                    {"cost": 0, "error": "error"}, {"credits": 1, "adjustments": ["resolution"]}):
            self.cli.return_value = response(bad)
            self.invoke(self.run_args, 1)
        for call in self.cli.call_args_list:
            self.assertEqual(call.args[0][1:3], ["generate", "cost"])
            self.assertNotIn(self.prompt, call.args[0])
        self.assertFalse(self.folder.exists())

    def test_e2e_quote_submit_download_and_no_duplicate_charge(self):
        self.cli.side_effect = [response({"credits": 1.5}), response([COMPLETED])]
        result = self.invoke(self.run_args)
        self.assertEqual(result["artifact"]["sha256"], hashlib.sha256(HEADER).hexdigest())
        self.assertEqual((self.folder / "result.png").read_bytes(), HEADER)
        self.assertEqual(json.loads((self.folder / "provenance.json").read_text()), result)
        for file in self.folder.glob("*.json"):
            self.assertNotIn("redacted_fixture", file.read_text())
            self.assertNotIn(self.prompt, file.read_text())
        call = self.cli.call_args_list[1]
        self.assertFalse(call.kwargs["shell"])
        self.assertEqual(call.args[0], ["/trusted/higgsfield", "generate", "create", "gpt_image_2_6",
                                       "--prompt", self.prompt, "--aspect_ratio", "16:9",
                                       "--resolution", "2k", "--wait", "--json"])
        self.invoke(self.run_args, 1)
        self.assertEqual(self.cli.call_count, 2)

    def test_timeout_then_manual_recovery_get_only(self):
        self.cli.side_effect = [response({"cost": 0}), subprocess.TimeoutExpired(self.prompt, 1),
                                response(COMPLETED)]
        self.invoke(self.run_args, 1)
        self.invoke(self.run_args, 1)
        result = self.invoke(self.get_args)
        self.assertEqual(result["source"], "operator_linked")
        self.assertEqual(self.cli.call_args.args[0][1:], ["generate", "get", JOB, "--json"])

    def test_failed_job_then_recover_recorded_id_only(self):
        self.cli.side_effect = [response({"credits": 1}), response([{**COMPLETED, "status": "queued"}]),
                                response(COMPLETED)]
        self.invoke(self.run_args, 1)
        self.assertFalse((self.folder / "provenance.json").exists())
        self.opener.assert_not_called()
        self.invoke(self.get_args[:-1] + ["f" + JOB[1:]], 1)
        self.assertEqual(self.invoke(self.get_args)["source"], "recorded_job")

    def test_untrusted_output_urls_and_redirects(self):
        for bad in ("http://cdn.higgsfield.ai/a", "https://cdn.higgsfield.ai.example/a",
                    "https://cdn.higgsfield.ai@localhost/a", "file:///tmp/anything",
                    "https://localhost/"):
            with self.assertRaises(ValueError):
                hf._download(bad, self.root, "image")
        with self.assertRaises(ValueError):
            hf.NoRedirect().redirect_request(None)
        self.opener.assert_not_called()

    def test_reject_truncated_oversize_and_html(self):
        with patch.object(hf, "MAX_BYTES", len(HEADER)):
            for raw in (b"<html>expired</html>", HEADER + b"x", HEADER):
                src = Stream(raw)
                src.headers = {"Content-Length": "42"} if raw == HEADER else {}
                self.opener.return_value.open.return_value = src
                with self.assertRaises(ValueError):
                    hf._download(URL, self.root, "image")
        self.assertFalse((self.root / "result.png").exists())

    def test_video_signature_and_duration(self):
        self.request.write_text(json.dumps({"model": "seedance_2_5", "prompt": "motion",
                                            "params": {"duration": 5, "resolution": "720p"}}))
        info, _ = hf.plan(self.request)
        self.assertIn("5", hf._params(info))
        self.assertEqual(hf._extension(b"\0\0\0\x18ftypisom", "video"), "mp4")
        with self.assertRaises(ValueError):
            hf._extension(HEADER, "video")
