"""Append-only asset pins and file evidence. No network or third-party dependencies."""
import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}")
_HASH = re.compile(r"[a-f0-9]{64}")
_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])", re.I)
_FIELDS = {"id", "version", "path", "depends_on", "evidence"}


def _require(valid, why):
    if not valid:
        raise ValueError(why)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate key: {key}")
        result[key] = value
    return result


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _read(path):
    info = path.lstat()
    _require(not _link(info) and stat.S_ISREG(info.st_mode), f"expected regular manifest: {path}")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)


def _parts(name):
    _require(isinstance(name, str) and name and name.isprintable()
             and not re.search(r'[\\:*?"<>|\x00-\x1f]', name),
             "expected relative file path with / separators")
    parts = name.split("/")
    for part in parts:
        _require(part and not part.endswith((" ", "."))
                 and not _DEVICE.fullmatch(part.partition(".")[0].rstrip()),
                 f"unsafe path: {name}")
    return parts


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _digest(root, name):
    """Reject links anywhere beneath the trusted root. Pin parent FDs on POSIX."""
    parts = _parts(name)
    pinned = os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    parent_fd = None
    try:
        if pinned:
            flags |= os.O_NOFOLLOW
            parent_fd = os.open(root, flags | os.O_DIRECTORY)
        current = root
        for part in parts[:-1]:
            current /= part
            info = current.lstat()
            _require(not _link(info) and stat.S_ISDIR(info.st_mode), f"unsafe directory: {name}")
            if pinned:
                next_fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent_fd)
                os.close(parent_fd)
                parent_fd = next_fd
        target = current / parts[-1]
        before = target.lstat()
        _require(not _link(before) and stat.S_ISREG(before.st_mode), f"not a regular file: {name}")
        _require(before.st_size > 0, f"empty file: {name}")
        fd = os.open(parts[-1] if pinned else target, flags, dir_fd=parent_fd)
        with os.fdopen(fd, "rb") as stream:
            _require(_stamp(os.fstat(fd)) == _stamp(before), f"file replaced: {name}")
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
            _require(_stamp(os.fstat(fd)) == _stamp(before) == _stamp(target.lstat()),
                     f"file changed during verification: {name}")
            return digest.hexdigest()
    finally:
        if parent_fd is not None:
            os.close(parent_fd)


def _check_row(row, locked):
    fields = _FIELDS | ({"sha256"} if locked else set())
    _require(isinstance(row, dict) and row.keys() == fields, f"expected fields: {sorted(fields)}")
    _require(isinstance(row["depends_on"], dict), "depends_on must be a map")
    for key, version in [(row["id"], row["version"]), *row["depends_on"].items()]:
        _require(isinstance(key, str) and _ID.fullmatch(key), "invalid asset ID")
        _require(type(version) is int and version > 0, f"{key} needs a positive integer version")
    _require(row["id"] not in row["depends_on"], "self dependency")
    _require(isinstance(row["evidence"], list), "evidence must be a list")
    paths = set()
    for item in [row if locked else row["path"], *row["evidence"]]:
        if locked:
            if item is not row:
                _require(isinstance(item, dict) and item.keys() == {"path", "sha256"},
                         "invalid evidence entry")
            _require(isinstance(item["sha256"], str) and _HASH.fullmatch(item["sha256"]),
                     "invalid sha256")
            name = item["path"]
        else:
            name = item
        _parts(name)
        _require(name.casefold() not in paths, "duplicate path in asset")
        paths.add(name.casefold())
    if locked:
        _require(all(e["sha256"] != row["sha256"] for e in row["evidence"]),
                 "an asset cannot serve as its own evidence")


def _order(graph):
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError(f"dependency cycle: {exc.args[1]}") from exc


def _validate(registry):
    _require(isinstance(registry, dict) and registry.keys() == {"schema", "assets"}
             and type(registry["schema"]) is int and registry["schema"] == 1,
             "expected registry schema 1")
    rows = registry["assets"]
    _require(isinstance(rows, list) and rows, "registry must include at least one asset")
    current, history = {}, {}
    for row in rows:
        _check_row(row, True)
        key, version = row["id"], row["version"]
        _require(key not in current or current[key]["version"] < version,
                 f"version must increase: {key}@{version}")
        current[key] = row
        history[key, version] = list(row["depends_on"].items())
    for key, pins in history.items():
        for pin in pins:
            _require(pin in history, f"{key} references an unknown pin: {pin}")
    _order(history)
    paths = {row["path"].casefold() for row in current.values()}
    _require(len(paths) == len(current), "two current assets share a path")
    order = _order({key: row["depends_on"] for key, row in current.items()})
    return {key: current[key] for key in order}


def _publish(path, data):
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2, sort_keys=True)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def adopt(plan, registry):
    """Record new versions intentionally; never refresh an existing checksum."""
    plan, registry = Path(plan), Path(registry)
    root = registry.parent.resolve(strict=True)
    _require(plan.resolve() != registry.resolve(), "plan and registry must differ")
    data = _read(plan)
    _require(isinstance(data, dict) and data.keys() == {"assets"}
             and isinstance(data["assets"], list) and data["assets"], "expected nonempty assets")
    lock = registry.with_name(registry.name + ".lock")
    with lock.open("x"):
        pass
    try:
        if os.path.lexists(registry):
            db = _read(registry)
            _validate(db)
        else:
            db = {"schema": 1, "assets": []}
        added = {}
        for row in data["assets"]:
            _check_row(row, False)
            key = row["id"]
            _require(key not in added, f"duplicate asset in plan: {key}")
            for name in [row["path"], *row["evidence"]]:
                _require(name.casefold() not in {registry.name.casefold(), lock.name.casefold()},
                         "registry and lock cannot be evidence or assets")
            db["assets"].append({
                **row, "sha256": _digest(root, row["path"]),
                "evidence": [{"path": p, "sha256": _digest(root, p)} for p in row["evidence"]],
            })
            added[key] = row["version"]
        _validate(db)
        _publish(registry, db)
        return {"ok": True, "adopted": added}
    finally:
        lock.unlink(missing_ok=True)


def verify(registry, release=False, changed=()):
    """Verify current bytes, pinned versions and transitive health, upstream first."""
    registry = Path(registry)
    rows = _validate(_read(registry))
    root = registry.parent.resolve(strict=True)
    changed = set(changed)
    _require(changed <= rows.keys(), f"unknown changes: {sorted(changed - rows.keys())}")
    issues = {}
    for key, row in rows.items():
        reasons = ["hypothetical change"] if key in changed else []
        for dep, pin in row["depends_on"].items():
            if rows[dep]["version"] != pin:
                reasons.append(f"pinned {dep}@{pin}, current {rows[dep]['version']}")
            elif dep in issues:
                reasons.append(f"stale dependency: {dep}")
        if release and not row["evidence"]:
            reasons.append("release requires evidence")
        for item in [row, *row["evidence"]]:
            path = item["path"]
            try:
                if _digest(root, path) != item["sha256"]:
                    reasons.append(f"SHA-256 mismatch: {path}")
            except FileNotFoundError:
                reasons.append(f"missing: {path}")
            except (OSError, ValueError) as exc:
                reasons.append(f"unverified: {path}: {exc}")
        if reasons:
            issues[key] = reasons
    return {
        "ok": not issues, "release": release,
        "current": {k: r["version"] for k, r in rows.items()},
        "stale": sorted(issues), "issues": issues,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("adopt", help="pin files after review; this does not approve release")
    add.add_argument("plan", type=Path)
    add.add_argument("--registry", type=Path, required=True)
    for action in ("verify", "stale"):
        sub = commands.add_parser(action)
        sub.add_argument("registry", type=Path)
        sub.add_argument("--release", action="store_true", help="require evidence for all assets")
        if action == "stale":
            sub.add_argument("--changed", action="append", default=[], metavar="ASSET_ID")
    args = parser.parse_args(argv)
    try:
        if args.command == "adopt":
            report = adopt(args.plan, args.registry)
        else:
            report = verify(args.registry, args.release, getattr(args, "changed", ()))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report["ok"] else 1
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
