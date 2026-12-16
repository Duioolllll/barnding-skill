"""Compile a brand's supplied identity into DTCG-style tokens, CSS and a contrast gate."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

THEMES = ("light", "dark")
ROLES = ("background", "surface", "text", "muted", "accent", "onAccent", "border", "focus")
GENERIC = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui",
           "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded", "math",
           "emoji", "fangsong"}
# Default, inclusive minimum, inclusive maximum.
LIMITS = {
    "minTextContrast": (4.5, 4.5, 21), "minControlContrast": (3, 3, 21),
    "baseSizePx": (16, 12, 32), "typeScale": (1.25, 1, 1.6),
    "spacePx": (4, 1, 16), "radiusPx": (8, 0, 64), "durationMs": (180, 0, 1200),
}
BLACK, WHITE = "#000000", "#FFFFFF"


def _object(value, field, allowed=None):
    if not isinstance(value, dict):
        raise ValueError(f"{field}: expected an object")
    if allowed is not None:
        extra = sorted(set(value) - set(allowed))
        if extra:
            raise ValueError(f"{field}: unexpected keys: {', '.join(extra)}")
    return value


def _hex(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{field}: expected opaque #RRGGBB")
    return value.upper()


def _channels(color):
    return bytes.fromhex(color[1:])


def _luminance(color):
    rgb = [v / 255 for v in _channels(color)]
    r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a, b):
    """WCAG sRGB ratio. Do not round before deciding a pass."""
    dim, bright = sorted((_luminance(a), _luminance(b)))
    return (bright + 0.05) / (dim + 0.05)


def _mix(start, end, t):
    return "#" + "".join(f"{round(a + (b - a) * t):02X}"
                         for a, b in zip(_channels(start), _channels(end)))


def _fit(seed, backgrounds, threshold, *, labels=(), label_minimum=4.5):
    """First passing sample on either tint/shade ray; retain best if impossible."""
    best, score = seed, 0.0
    for step in range(256):
        for endpoint in (BLACK, WHITE):
            sample = _mix(seed, endpoint, step / 255)
            margin = min(contrast_ratio(sample, bg) for bg in backgrounds) / threshold
            if labels:
                readable = max(contrast_ratio(sample, text) for text in labels)
                margin = min(margin, readable / label_minimum)
            if margin >= 1:
                return sample
            if margin > score:
                best, score = sample, margin
    return best


def _theme(primary, theme, supplied, limits, derive):
    field = f"palette.{theme}"
    values = {key: _hex(value, f"{field}.{key}")
              for key, value in _object(supplied, field, ROLES).items()}
    missing = [key for key in ROLES if key not in values]
    if not derive and missing:
        raise ValueError(f"{field}: missing {', '.join(missing)}; supply them or pass --derive")
    if not missing:
        return values, []
    light = theme == "light"
    bg = values.setdefault("background", _mix(WHITE if light else BLACK, primary, 0.04 if light else 0.08))
    surface = values.setdefault("surface", WHITE if light else _mix(bg, WHITE, 0.07))
    backdrops = (bg, surface)
    ink = max((BLACK, WHITE), key=lambda c: min(contrast_ratio(c, b) for b in backdrops))
    text, control = limits["minTextContrast"], limits["minControlContrast"]
    if "text" not in values:
        values["text"] = _fit(_mix(ink, primary, 0.08), backdrops, text)
    if "muted" not in values:
        values["muted"] = _fit(_mix(bg, values["text"], 0.53), backdrops, text)
    if "accent" not in values:
        labels = (values["onAccent"],) if "onAccent" in values else (BLACK, WHITE)
        values["accent"] = _fit(primary, backdrops, control, labels=labels, label_minimum=text)
    if "onAccent" not in values:
        values["onAccent"] = max((BLACK, WHITE), key=lambda c: contrast_ratio(c, values["accent"]))
    if "border" not in values:
        values["border"] = _fit(_mix(bg, values["text"], 0.35), backdrops, control)
    if "focus" not in values:
        values["focus"] = _fit(values["accent"], backdrops, control)
    return values, missing


def _families(raw, field):
    families = [raw] if isinstance(raw, str) else raw
    if not isinstance(families, list) or not 1 <= len(families) <= 12:
        raise ValueError(f"{field}: expected a family name or 1–12 names")
    for name in families:
        if (not isinstance(name, str) or not re.fullmatch(r"[\w .-]{1,100}", name)
                or name != name.strip() or not any(ch.isalnum() for ch in name)):
            raise ValueError(f"{field}: invalid family name; supply an array, not raw CSS")
    return families


def _constraints(raw):
    _object(raw, "tokenConstraints", LIMITS)
    result = {}
    for key, (default, low, high) in LIMITS.items():
        value = raw.get(key, default)
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"tokenConstraints.{key}: expected number from {low} to {high}")
        result[key] = value
    return result


def _token(kind, value):
    return {"$type": kind, "$value": value}


def _color(hex_value):
    return _token("color", {"colorSpace": "srgb", "components": [v / 255 for v in _channels(hex_value)],
                            "alpha": 1, "hex": hex_value})


def _check(theme, fg_key, fg, bg_key, bg, minimum):
    ratio = contrast_ratio(fg, bg)
    return {"theme": theme, "pair": f"{fg_key}/{bg_key}", "foreground": fg, "background": bg,
            "ratio": ratio, "minimum": minimum, "pass": ratio >= minimum}


def _contrast(colors, limits):
    checks = []
    text, control = limits["minTextContrast"], limits["minControlContrast"]
    for theme, roles in colors.items():
        for bg in ("background", "surface"):
            for fg in ("text", "muted", "accent", "border", "focus"):
                minimum = text if fg in ("text", "muted") else control
                checks.append(_check(theme, fg, roles[fg], bg, roles[bg], minimum))
        checks.append(_check(theme, "onAccent", roles["onAccent"], "accent", roles["accent"], text))
    return checks


def _css_family(names):
    return ", ".join(name if name in GENERIC else f'"{name}"' for name in names)


def _emit(name, primary, fonts, limits, colors):
    data = {"$description": name, "color": {"primary": _color(primary)}, "font": {}}
    common = [f"  --bc-primary: {primary};"]
    for role, names in fonts.items():
        data["font"][role] = _token("fontFamily", names)
        common.append(f"  --bc-font-{role}: {_css_family(names)};")

    for group, scale in (("size", [limits["typeScale"] ** n for n in (-2, -1, 0, 1, 2, 3)]),
                         ("space", [1, 2, 4, 6, 8, 12])):
        base = limits["baseSizePx" if group == "size" else "spacePx"]
        data[group] = {}
        for step, factor in zip(("xs", "sm", "md", "lg", "xl", "2xl"), scale):
            value = round(base * factor, 3)
            data[group][step] = _token("dimension", {"value": value, "unit": "px"})
            common.append(f"  --bc-{group}-{step}: {value}px;")
    for role, kind, unit, value in (("radius", "dimension", "px", limits["radiusPx"]),
                                   ("duration", "duration", "ms", limits["durationMs"])):
        data[role] = _token(kind, {"unit": unit, "value": value})
        common.append(f"  --bc-{role}: {value}{unit};")

    css = [":root {", *common, "}"]
    for theme, values in colors.items():
        data["color"][theme] = {role: _color(values[role]) for role in ROLES}
        styles = [f"  color-scheme: {theme};"]
        for role in ROLES:
            key = "on-accent" if role == "onAccent" else role
            styles.append(f"  --bc-{key}: {values[role]};")
        selector = (":root, " if theme == "light" else "") + f'[data-theme="{theme}"]'
        css.extend([selector + " {", *styles, "}"])
        if theme == "dark":
            css.extend(["@media (prefers-color-scheme: dark) {", "  :root:not([data-theme]) {",
                        *("  " + line for line in styles), "  }", "}"])
    css.extend(["@media (prefers-reduced-motion: reduce) {", "  :root { --bc-duration: 0ms; }", "}"])
    return data, "\n".join(css) + "\n"


def generate(brand, *, derive=False):
    """Build and return (tokens, CSS, contrast report) with no filesystem writes."""
    _object(brand, "brand document")
    identity = _object(brand.get("identity", {}), "identity")
    name = brand.get("brand", identity.get("name"))
    if not isinstance(name, str) or not name.strip():
        raise ValueError("expected nonempty brand or identity.name")
    if "name" in identity and identity["name"] != name:
        raise ValueError("brand and identity.name disagree")
    palette = _object(brand.get("palette", {}), "palette", ("primary", *THEMES))
    primary = _hex(palette.get("primary"), "palette.primary")
    raw = _object(brand.get("fonts", {}), "fonts", ("body", "heading"))
    body = _families(raw.get("body", ["system-ui", "sans-serif"]), "fonts.body")
    fonts = {"body": body, "heading": _families(raw.get("heading", body), "fonts.heading")}
    limits = _constraints(brand.get("tokenConstraints", {}))
    colors, derived = {}, {}
    for theme in THEMES:
        colors[theme], derived[theme] = _theme(primary, theme, palette.get(theme, {}), limits, derive)
    tokens, css = _emit(name.strip(), primary, fonts, limits, colors)
    checks = _contrast(colors, limits)
    report = {"brand": name.strip(), "constraints": limits, "derived": derived, "checks": checks,
              "pass": all(check["pass"] for check in checks)}
    return tokens, css, report


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _reject_constant(value):
    raise ValueError(f"non-JSON number: {value}")


def _json(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode()


def write(brand_path, out, *, derive=False):
    source, destination = Path(brand_path), Path(out)
    payload = source.read_bytes()
    brand = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_pairs, parse_constant=_reject_constant)
    tokens, css, report = generate(brand, derive=derive)
    outputs = {"tokens.json": _json(tokens), "tokens.css": css.encode()}
    report["inputSha256"] = hashlib.sha256(payload).hexdigest()
    report["sha256"] = {name: hashlib.sha256(value).hexdigest() for name, value in outputs.items()}
    outputs["contrast.json"] = _json(report)
    destination.mkdir(parents=True, exist_ok=True)
    for filename in outputs:
        target = destination / filename
        if target.is_symlink() or target.resolve() == source.resolve() or (target.exists() and not target.is_file()):
            raise ValueError(f"refusing output target: {target}")
    # Stage files first and publish the hash-bearing report last.
    with tempfile.TemporaryDirectory(dir=destination) as stage:
        for filename, content in outputs.items():
            (Path(stage) / filename).write_bytes(content)
        for filename in outputs:
            os.replace(Path(stage) / filename, destination / filename)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brand", type=Path, help="UTF-8 brand JSON")
    parser.add_argument("--out", required=True, type=Path, help="token output directory")
    parser.add_argument("--derive", action="store_true", help="fill missing theme colors, retain explicit choices")
    args = parser.parse_args(argv)
    try:
        report = write(args.brand, args.out, derive=args.derive)
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    failures = [item for item in report["checks"] if not item["pass"]]
    print(f"{len(report['checks'])} contrast checks, {len(failures)} failed: {args.out / 'contrast.json'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
