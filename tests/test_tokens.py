"""Offline contract, color and CLI tests. All test inputs are generated locally."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from brand_counterproof import tokens


def source():
    return {"brand": "시험 01", "palette": {"primary": "#3465b3"}}


class TokenTest(unittest.TestCase):
    def test_derived_roles_are_reproducible_and_brand_specific(self):
        for color in ("#000000", "#FFFFFF", "#777777", "#0022AA", "#FFEA00"):
            with self.subTest(color=color):
                brief = {"identity": {"name": "Unit"}, "palette": {"primary": color}}
                result = tokens.generate(brief, derive=True)
                tree, css, report = result
                self.assertEqual(result, tokens.generate(brief, derive=True))
                self.assertEqual(tree["color"]["primary"]["$value"]["hex"], color)
                self.assertTrue(report["pass"])
                self.assertEqual(len(report["checks"]), 22)
                self.assertEqual(len(report["derived"]["dark"]), 8)
                self.assertIn(f"--bc-primary: {color};", css)
                self.assertIn("@media (prefers-color-scheme: dark)", css)
                self.assertIn("@media (prefers-reduced-motion: reduce)", css)
                self.assertEqual(brief["palette"], {"primary": color})
        self.assertNotEqual(tokens.generate(source(), derive=True)[0]["color"]["light"],
                            tree["color"]["light"])

    def test_derived_accent_respects_explicit_label_and_stricter_threshold(self):
        brief = source()
        brief["palette"]["primary"] = "#777777"
        brief["palette"]["light"] = {"onAccent": "#FFFFFF"}
        brief["tokenConstraints"] = {"minTextContrast": 7}
        tree, _, report = tokens.generate(brief, derive=True)
        self.assertTrue(report["pass"])
        self.assertNotEqual(tree["color"]["light"]["accent"]["$value"]["hex"], "#777777")
        self.assertEqual(tree["color"]["light"]["onAccent"]["$value"]["hex"], "#FFFFFF")

    def test_strict_round_trip(self):
        brief = source()
        with self.assertRaisesRegex(ValueError, "--derive"):
            tokens.generate(brief)
        tree, css, _ = tokens.generate(brief, derive=True)
        for theme in ("light", "dark"):
            brief["palette"][theme] = {
                k: token["$value"]["hex"] for k, token in tree["color"][theme].items()
            }
        strict, stylesheet, report = tokens.generate(brief)
        self.assertEqual(tree, strict)
        self.assertEqual(css, stylesheet)
        self.assertEqual(report["derived"], {"light": [], "dark": []})

    def test_ratio_is_symmetric_and_gate_never_rounds_up(self):
        self.assertEqual(tokens.contrast_ratio("#000000", "#FFFFFF"), 21)
        self.assertEqual(tokens.contrast_ratio("#FFFFFF", "#000000"), 21)
        self.assertEqual(tokens.contrast_ratio("#777777", "#777777"), 1)
        brief = source()
        brief["palette"]["light"] = {"text": "#006ffb", "background": "#FFFFFF"}
        _, css, report = tokens.generate(brief, derive=True)
        pair = next(c for c in report["checks"] if c["theme"] == "light" and c["pair"] == "text/background")
        self.assertEqual(round(pair["ratio"], 2), 4.5)
        self.assertFalse(pair["pass"])
        self.assertFalse(report["pass"])
        self.assertIn("--bc-text: #006FFB;", css)
        self.assertNotIn("text", report["derived"]["light"])

    def test_preserve_approved_choices_and_independent_contract(self):
        brief = source()
        brief["contrast"] = [{"theme": "light", "foreground": "#FFF000", "background": "#FFF000"}]
        brief["palette"]["light"] = {"accent": "#123456", "background": "#FFFFFF"}
        brief["fonts"] = {"body": ["한글 폰트", "system-ui"], "heading": "Unit Sans"}
        brief["tokenConstraints"] = {"durationMs": 0, "radiusPx": 3, "spacePx": 6, "baseSizePx": 20}
        tree, css, report = tokens.generate(brief, derive=True)
        self.assertTrue(report["pass"])
        self.assertEqual(tree["font"]["heading"]["$value"], ["Unit Sans"])
        self.assertEqual(tree["space"]["md"]["$value"], {"value": 24, "unit": "px"})
        self.assertEqual(tree["size"]["md"]["$value"]["value"], 20)
        self.assertIn('--bc-font-body: "한글 폰트", system-ui;', css)
        self.assertIn("--bc-accent: #123456;", css)
        self.assertIn("--bc-radius: 3px;", css)
        self.assertEqual(tree["duration"]["$value"], {"value": 0, "unit": "ms"})
        del brief["palette"]
        with self.assertRaisesRegex(ValueError, "palette.primary"):
            tokens.generate(brief, derive=True)

    def test_reject_invalid_or_ambiguous_tokens(self):
        cases = [
            {"brand": " "}, {"identity": {"name": "other"}},
            {"fonts": {"body": []}}, {"fonts": {"heading": "x; } body { color: red"}},
            {"palette": {"primary": "#AAA"}}, {"palette": {"primary": "#12345600"}},
            {"palette": {"primary": "#AAAAAA", "dark": {"backdrop": "#ffffff"}}},
            {"palette": {"primary": "#AAAAAA", "light": {"text": None}}},
            {"tokenConstraints": {"minControlContrast": 2}}, {"tokenConstraints": {"durationMs": True}},
            {"tokenConstraints": {"baseSizePx": 5000}}, {"tokenConstraints": {"spacesPx": 4}},
        ]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(ValueError):
                tokens.generate({**source(), **change}, derive=True)

    def test_publish_hashes_and_fail_on_insufficient_contrast(self):
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
            path, out = Path(td) / "input.json", Path(td) / "output"
            path.write_text(json.dumps(source()), encoding="utf-8")
            args = [str(path), "--out", str(out), "--derive"]
            self.assertEqual(tokens.main(args), 0)
            files = {p.name: p.read_bytes() for p in out.iterdir()}
            self.assertEqual(set(files), {"tokens.json", "tokens.css", "contrast.json"})
            report = json.loads(files["contrast.json"])
            self.assertEqual(report["inputSha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            for name in ("tokens.json", "tokens.css"):
                self.assertEqual(report["sha256"][name], hashlib.sha256(files[name]).hexdigest())
            self.assertEqual(tokens.main(args), 0)
            self.assertEqual(files, {p.name: p.read_bytes() for p in out.iterdir()})
            brief = source()
            brief["palette"]["dark"] = {"accent": "#343434", "onAccent": "#343434"}
            path.write_text(json.dumps(brief), encoding="utf-8")
            self.assertEqual(tokens.main(args), 1)
            self.assertFalse(json.loads((out / "contrast.json").read_bytes())["pass"])

    def test_invalid_file_cannot_overwrite_previous_build_or_source(self):
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stderr(io.StringIO()):
            path, out = Path(td) / "bad.json", Path(td)
            target = out / "tokens.json"
            target.write_text(json.dumps(source()), encoding="utf-8")
            previous = target.read_bytes()
            for raw in ('{"brand":"X","brand":"Y"}', '{"value":NaN}', '[]', 'not json'):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(SystemExit) as exc:
                    tokens.main([str(path), "--out", str(out), "--derive"])
                self.assertEqual(exc.exception.code, 2)
                self.assertEqual(previous, target.read_bytes())
            with self.assertRaisesRegex(ValueError, "refusing output"):
                tokens.write(target, out, derive=True)
            self.assertEqual(previous, target.read_bytes())
            self.assertFalse((out / "tokens.css").exists())


if __name__ == "__main__":
    unittest.main()
