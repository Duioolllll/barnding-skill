"""Small generated test inputs only. No client files or external requests."""
from contextlib import redirect_stdout, redirect_stderr
from io import BytesIO, StringIO
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

from brand_counterproof import visual


class VisualTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.entry = self.root / "index.html"
        self.entry.write_text("<!doctype html><body>OK", encoding="utf-8")
        self.base = self.root / "baseline"
        self.out = self.root / "out"

    def test_local_files_only(self):
        css = self.root / "test.css"
        css.write_text("body{}", encoding="utf-8")
        self.assertEqual(visual._resource(visual.ORIGIN + "/test.css?1", self.entry, ()), css)
        (self.root / "test.env").touch()
        self.out.mkdir()
        (self.out / "capture.png").touch()
        for url in ["file:///etc/passwd", "https://elsewhere.invalid/file.jpg",
                    "https://brand.invalid.evil.invalid/test.css", visual.ORIGIN + "/test.env",
                    visual.ORIGIN + "/out/capture.png", visual.ORIGIN + "/%2E%2E/test.css",
                    visual.ORIGIN + "/dir%5Ctest.css", visual.ORIGIN + "/.secret.jpg"]:
            with self.subTest(url=url), self.assertRaises((OSError, ValueError)):
                visual._resource(url, self.entry, (self.out,))

    def test_symlinks_rejected(self):
        linked = self.root / "alias.css"
        try:
            linked.symlink_to(self.entry)
        except OSError:
            self.skipTest("host does not permit symlinks")
        with self.assertRaises(ValueError):
            visual._resource(visual.ORIGIN + "/alias.css", self.entry, ())
        with self.assertRaises(ValueError):
            visual._atomic(linked, b"wrong")
        self.assertTrue(self.entry.read_text().startswith("<!doctype"))

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Install the visual extra")
    def test_thresholds_and_size(self):
        from PIL import Image
        ref, diff = self.root / "ref.png", self.root / "diff.png"
        im = Image.new("RGB", (10, 10), "white")
        im.save(ref)
        im.putpixel((0, 0), (240, 254, 255))
        data = BytesIO()
        im.save(data, format="PNG")
        result = visual._compare(ref, data.getvalue(), diff, 14, 0.009)
        self.assertEqual((result["status"], result["changed_pixels"]), ("changed", 1))
        self.assertEqual(visual._compare(ref, data.getvalue(), diff, 14, 0.01)["status"], "passed")
        self.assertEqual(visual._compare(ref, data.getvalue(), diff, 15, 0)["changed_pixels"], 0)
        im.resize((9, 10)).save(ref)
        self.assertEqual(visual._compare(ref, data.getvalue(), diff, 0, 0)["status"], "size-mismatch")

    def cli(self, mode, code, *options):
        args = [mode, str(self.entry), "--baseline", str(self.base), "--out", str(self.out)]
        log = StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            self.assertEqual(visual.main(args + list(options)), code, log.getvalue())

    @unittest.skipUnless(os.getenv("BRAND_VISUAL_INTEGRATION") == "1", "opt-in Chromium test")
    def test_real_browser(self):
        from PIL import Image
        self.entry.write_text('<!doctype html><link rel="stylesheet" href="test.css"><body>'
                              '<script>document.body.style.background="red"</script>', encoding="utf-8")
        css = self.root / "test.css"
        css.write_text("""
            @media(prefers-reduced-motion: reduce) {
              body {background:#123456}
              @media(prefers-color-scheme:dark) {
                html[data-theme=dark] body {background:#234567}
              }
            }""", encoding="utf-8")
        self.cli("check", 1)
        self.assertFalse(self.base.exists())
        self.cli("approve", 0)
        originals = {p: p.read_bytes() for p in self.base.glob("*.png")}
        self.assertEqual(len(originals), 4)
        for path in originals:
            view, scheme = path.stem.split("-")
            with Image.open(path) as shot:
                self.assertEqual(shot.size, visual.VIEWS[view])
                pixel = (18, 52, 86) if scheme == "light" else (35, 69, 103)
                self.assertEqual(shot.getpixel((5, 5))[:3], pixel)
        self.cli("check", 0)
        self.assertTrue(all(v["changed_pixels"] == 0 for v in self.report()))
        with css.open("a", encoding="utf-8") as f:
            f.write("@media(max-width:500px){body{background:#000!important}}")
        self.cli("check", 1)
        for v in self.report():
            self.assertEqual(v["changed_ratio"], 1 if v["id"].startswith("mobile") else 0)
            self.assertTrue((self.out / v["diff"]).is_file())
        self.cli("check", 2, "--out", str(self.base / "subdir"))
        self.cli("check", 2, "--ratio", "nan")
        self.entry.write_text('<!doctype html><img src="https://elsewhere.invalid/test.png">',
                              encoding="utf-8")
        self.cli("approve", 2)
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})

    def report(self):
        return json.loads((self.out / "visual.json").read_text(encoding="utf-8"))["variants"]
