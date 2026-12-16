#!/usr/bin/env python3
"""Check a UTF-8 brand contract locally. No files written; no network access.

Exit codes: 0 structurally valid (draft may be on hold), 1 --release blocked,
2 invalid contract / input. Only contract fields in references/proofs.md and optional claims are
checked. This is a record check, NOT rights clearance or a perceptual test.
"""
import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

PROOFS = ("no_logo", "swap", "resize", "reduced_motion")
RGB = re.compile(r"#[0-9a-fA-F]{6}")
LIMIT = 4.5  # Opaque, normal-size text pairs. No rounding before comparison.


def color_ratio(fg, bg):
    """Relative luminance: https://www.w3.org/TR/WCAG22/#dfn-relative-luminance"""
    def luminance(color):
        channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
        rgb = [c/12.92 if c <= 0.04045 else ((c+.055)/1.055)**2.4 for c in channels]
        return sum(k * c for k, c in zip((.2126, .7152, .0722), rgb))
    low, high = sorted((luminance(fg), luminance(bg)))
    return (high + .05) / (low + .05)


def normal(value):
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join("".join(c for c in value if unicodedata.category(c) != "Cf").split())


def check(data):
    errors, blockers, ratios = [], [], []

    def obj(value, path):
        if isinstance(value, dict):
            return value
        errors.append(f"{path}: expected an object")
        return {}

    def items(value, path):
        if isinstance(value, list):
            return value
        errors.append(f"{path}: expected a list")
        return []

    def text(value, path):
        key = normal(value)
        if not key:
            errors.append(f"{path}: expected nonblank text")
        return key

    def enum(value, path, choices):
        if value not in choices:
            errors.append(f"{path}: choose {' / '.join(choices)}")

    def claim(value, path):
        row = obj(value, path)
        text(row.get("text"), path + ".text")
        status = row.get("status")
        enum(status, path + ".status", ("supported", "hypothesis", "rejected"))
        evidence = items(row.get("evidence"), path + ".evidence")
        for i, entry in enumerate(evidence):
            text(entry, f"{path}.evidence[{i}]")
        if status != "supported" or not evidence:
            blockers.append(f"{path}: requires supported status and documented evidence")

    data = obj(data, "contract")
    text(data.get("brand"), "brand")
    claim(data.get("promise"), "promise")
    for i, entry in enumerate(items(data.get("claims", []), "claims")):
        claim(entry, f"claims[{i}]")

    anchor = obj(data.get("anchor"), "anchor")
    rules = {text(anchor.get(k), "anchor." + k): "anchor." + k for k in ("visual", "voice")}
    for field in ("flex", "forbidden"):
        entries = items(data.get(field), field)
        if not entries:
            errors.append(f"{field}: supply at least one rule")
        for i, entry in enumerate(entries):
            key = text(entry, f"{field}[{i}]")
            if key and key in rules:
                errors.append(f"{field}[{i}]: duplicates {rules[key]}")
            rules[key] = f"{field}[{i}]"

    proofs = obj(data.get("proofs", {}), "proofs")
    for name in PROOFS:
        if name not in proofs:
            blockers.append(f"proofs.{name}: missing")
    for name, value in proofs.items():
        path = "proofs." + name
        row = obj(value, path)
        status = row.get("status")
        choices = ("pass", "fail", "pending")
        if name == "reduced_motion":
            choices += ("na",)
        enum(status, path + ".status", choices)
        text(row.get("evidence"), path + ".evidence")
        if status not in ("pass", "na"):
            blockers.append(f"{path}: requires a recorded pass")

    assets = items(data.get("assets"), "assets")
    if not assets:
        blockers.append("assets: no provenance recorded")
    for i, item in enumerate(assets):
        path = f"assets[{i}]"
        row = obj(item, path)
        for key in ("name", "source", "credit"):
            text(row.get(key), path + "." + key)
        enum(row.get("rights"), path + ".rights", ("original", "licensed", "unverified"))
        if row.get("rights") == "unverified":
            blockers.append(f"{path}: resolve rights or remove asset from outputs")

    pairs = items(data.get("contrast"), "contrast")
    if not pairs:
        blockers.append("contrast: no normal-text pairs recorded")
    for i, item in enumerate(pairs):
        path = f"contrast[{i}]"
        row = obj(item, path)
        enum(row.get("theme"), path + ".theme", ("light", "dark"))
        fg, bg = row.get("foreground"), row.get("background")
        if not all(isinstance(c, str) and RGB.fullmatch(c) for c in (fg, bg)):
            errors.append(f"{path}: expected foreground/background as opaque #RRGGBB")
            continue
        ratio = color_ratio(fg, bg)
        ratios.append({"pair": i, "ratio": ratio, "meets_4_5": ratio >= LIMIT})
        if ratio < LIMIT:
            blockers.append(f"{path}: below 4.5:1 for normal text")

    return {
        "status": "invalid" if errors else "hold" if blockers else "record_complete",
        "errors": errors, "blockers": blockers, "contrast": ratios,
        "scope": "Records and supplied color pairs only. Does not authenticate evidence, rights, recognition, or approve release."
    }


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field: {key!r}")
        result[key] = value
    return result


def invalid_constant(token):
    raise ValueError(f"not JSON: {token}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("contract", type=Path)
    p.add_argument("--release", action="store_true", help="also return exit 1 for unresolved records")
    args = p.parse_args()
    try:
        data = json.loads(args.contract.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"status": "invalid", "errors": [str(exc)]}), file=sys.stderr)
        return 2
    result = check(data)
    print(json.dumps(result, indent=2))
    if result["errors"]:
        return 2
    return int(args.release and bool(result["blockers"]))


if __name__ == "__main__":
    sys.exit(main())
