"""Render a trusted, static brand export offline; compare without self-approval."""
import argparse
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import mimetypes
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import quote, unquote, urlsplit

ORIGIN = "https://brand.invalid"
ASSETS = {".css", ".png", ".webp", ".jpg", ".jpeg", ".avif", ".ico",
          ".svg", ".woff", ".woff2", ".otf", ".ttf"}
CSP = ("default-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self' data:; form-action 'none'; "
       "frame-ancestors 'none'")
VIEWS = {"desktop": (1440, 900), "mobile": (390, 844)}


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("Refusing symlink: " + path.name)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _directory(value):
    path = Path(value).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Output and baseline directories cannot contain symlinks")
    return path.resolve()


def _resource(url, entry, forbidden):
    value = urlsplit(url)
    if not url.startswith(ORIGIN + "/") or value.netloc != "brand.invalid":
        raise ValueError("External resource")
    parts = unquote(value.path[1:], errors="strict").split("/")
    if any(not p or p.startswith(".") or any(c in p for c in ":\\\0") for p in parts):
        raise ValueError("Unsafe path")
    path = entry.parent
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("Symlink")
    resolved = path.resolve(strict=True)
    if (not resolved.is_relative_to(entry.parent)
            or any(resolved.is_relative_to(p) for p in forbidden)
            or (resolved != entry and resolved.suffix.lower() not in ASSETS)
            or not resolved.is_file() or resolved.stat().st_size > 32 * 1024 * 1024):
        raise ValueError("Disallowed resource")
    return resolved


def _capture(browser, entry, forbidden, view, scheme):
    width, height = VIEWS[view]
    failures = set()
    ctx = browser.new_context(
        viewport=dict(width=width, height=height), device_scale_factor=1,
        color_scheme=scheme, reduced_motion="reduce", java_script_enabled=False,
        service_workers="block", offline=True, accept_downloads=False,
        locale="en-US", timezone_id="UTC",
    )

    def serve(route):
        try:
            file = _resource(route.request.url, entry, forbidden)
            data = file.read_bytes()
        except (OSError, ValueError, RuntimeError):
            failures.add("unavailable or blocked resource")
            route.abort("blockedbyclient")
            return
        mime = ("text/html; charset=utf-8" if file == entry else
                mimetypes.guess_type(file.name)[0] or "application/octet-stream")
        route.fulfill(body=data, content_type=mime, headers={
            "Content-Security-Policy": CSP,
            "X-DNS-Prefetch-Control": "off", "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        })

    try:
        ctx.route("**/*", serve)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        page.on("console", lambda msg: failures.add("blocked or broken resource")
                if msg.type == "error" else None)
        page.on("requestfailed", lambda req: failures.add("request failed"))
        url = ORIGIN + "/" + quote(entry.name)
        page.goto(url, wait_until="load")
        # Settle static assets without executing any JS supplied by the document.
        page.evaluate("""async mode => {
          document.documentElement.dataset.theme = mode;
          for (const img of document.images) img.loading = 'eager';
          await Promise.all([...document.images].map(i => i.decode()));
          void document.body.offsetWidth;
          await document.fonts.ready;
          if ([...document.fonts].some(f => f.status === 'error'))
            throw Error('Font decode failure');
          void document.body.offsetWidth;
        }""", scheme)
        data = page.screenshot(type="png", animations="disabled", caret="hide",
                               scale="css", full_page=False)
        if failures or page.url != url:
            raise ValueError("Static capture rejected: " + ", ".join(sorted(failures)))
        return data
    finally:
        ctx.close()


def _compare(reference, actual, diff_path, threshold, ratio):
    from PIL import Image, ImageChops

    if reference.is_symlink():
        raise ValueError("Invalid baseline symlink")
    if not reference.is_file():
        return {"status": "missing"}
    expected = reference.read_bytes()
    with Image.open(BytesIO(expected)) as old, Image.open(BytesIO(actual)) as new:
        if old.format != "PNG":
            raise ValueError("Baseline must be PNG")
        result = {"baseline_sha256": sha256(expected).hexdigest()}
        if old.size != new.size:
            return dict(result, status="size-mismatch", baseline_size=list(old.size))
        delta = ImageChops.difference(old.convert("RGB"), new.convert("RGB"))
        r, g, b = delta.split()
        peak = ImageChops.lighter(r, ImageChops.lighter(g, b))
        mask = peak.point(lambda value: 255 if value > threshold else 0)
        count = mask.histogram()[255]
        fraction = count / (new.width * new.height)
        preview = new.convert("L").convert("RGB")
        preview.paste((255, 0, 95), mask=mask)
        buf = BytesIO()
        preview.save(buf, format="PNG")
        _atomic(diff_path, buf.getvalue())
        return dict(result, status="passed" if fraction <= ratio else "changed",
                    changed_pixels=count, changed_ratio=fraction,
                    peak_delta=peak.getextrema()[1], diff=diff_path.name)


def run(args):
    from playwright.sync_api import sync_playwright

    if Path(args.html).is_symlink():
        raise ValueError("Expected a real HTML entry, not a symlink")
    entry = Path(args.html).resolve(strict=True)
    if not entry.is_file() or entry.suffix.lower() not in (".html", ".htm"):
        raise ValueError("Expected a local .html or .htm file")
    base, out = map(_directory, (args.baseline, args.out))
    if (base.is_relative_to(out) or out.is_relative_to(base)
            or entry.is_relative_to(base) or entry.is_relative_to(out)):
        raise ValueError("Use separate baseline, output and source paths")
    if not 0 <= args.threshold < 255 or not 0 <= args.ratio < 1:
        raise ValueError("threshold: 0..254, ratio: [0,1)")
    report = dict(mode=args.mode, threshold=args.threshold, max_changed_ratio=args.ratio,
                  reduced_motion=True, playwright=version("playwright"), pillow=version("Pillow"),
                  variants=[])
    for view in VIEWS:
        for scheme in ("light", "dark"):
            ref = base / f"{view}-{scheme}.png"
            if ref.is_symlink() or (ref.exists() and not ref.is_file()):
                raise ValueError("Expected regular, non-symlink baselines")
    # Never leave an earlier passing report in place while this run is pending.
    _atomic(out / "visual.json", b'{"ok":false,"status":"incomplete"}\n')
    shots = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=args.chromium)
        try:
            report["chromium"] = browser.version
            for view in VIEWS:
                for scheme in ("light", "dark"):
                    key = f"{view}-{scheme}"
                    shots[key] = _capture(browser, entry, (base, out), view, scheme)
        finally:
            browser.close()

    # All four captures must succeed before explicit approval may change any baseline.
    for key, data in shots.items():
        reference = base / f"{key}.png"
        actual = out / f"{key}.actual.png"
        _atomic(actual, data)
        record = dict(id=key, viewport=VIEWS[key.split("-")[0]], actual=actual.name,
                      sha256=sha256(data).hexdigest(), baseline=reference.name)
        if args.mode == "approve":
            _atomic(reference, data)
            record.update(status="approved", baseline_sha256=record["sha256"])
        else:
            record.update(_compare(reference, data, out / f"{key}.diff.png",
                                   args.threshold, args.ratio))
        report["variants"].append(record)
    report["ok"] = all(item["status"] in ("passed", "approved") for item in report["variants"])
    _atomic(out / "visual.json", (json.dumps(report, indent=2) + "\n").encode())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("approve", "check"))
    parser.add_argument("html", help="Trusted static HTML entry; root is its containing directory")
    parser.add_argument("--baseline", required=True, help="Dedicated reference directory")
    parser.add_argument("--out", required=True, help="Separate capture and report directory")
    parser.add_argument("--threshold", type=int, default=0, help="Ignore RGB channel deltas <= N")
    parser.add_argument("--ratio", type=float, default=0.0, help="Allowed fraction of changed pixels")
    parser.add_argument("--chromium", default=os.getenv("BRAND_CHROMIUM"),
                        help="Optional path to a trusted Chromium executable")
    args = parser.parse_args(argv)
    try:
        from playwright.sync_api import Error
        from PIL import Image
    except ImportError:
        print("Install [visual] dependencies and Playwright Chromium.", file=sys.stderr)
        return 2
    try:
        report = run(args)
    except (Error, ValueError, OSError, RuntimeError, Image.DecompressionBombError) as exc:
        print(f"visual: {exc}", file=sys.stderr)
        return 2
    print(", ".join(f"{v['id']}: {v['status']}" for v in report["variants"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
