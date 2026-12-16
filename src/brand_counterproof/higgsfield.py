"""Single-output, prompt-only Higgsfield CLI workflow. Planning is entirely offline."""

import argparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import urlsplit

PROTOCOL = "counterproof.higgsfield/1"
MAX_BYTES = 128 * 1024 * 1024
# Restrict the public CLI surface: no media-path flags, references, batch or workflows.
MODELS = {"gpt_image_2_6": "image", "nano_banana_flash": "image", "seedance_2_5": "video"}
JOB_ID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "duplicate JSON key")
        obj[key] = value
    return obj


def read_json(path):
    raw = Path(path).read_bytes()
    require(len(raw) <= 1024 * 1024, "input exceeds 1 MiB")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique), hashlib.sha256(raw).hexdigest()


def plan(request, tokens=None):
    """Bind the request, optional compiled palette, and final prompt to one approval."""
    data, request_sha = read_json(request)
    require(isinstance(data, dict) and {"model", "prompt"} <= data.keys() <= {"model", "prompt", "params"},
            "expected model, prompt and optional params")
    model, prompt, params = data["model"], data["prompt"], data.get("params", {})
    require(isinstance(model, str) and model in MODELS, "unsupported model")
    require(isinstance(prompt, str) and 0 < len(prompt.strip()) <= 4000
            and len(prompt) <= 4000 and not prompt.lstrip().startswith(("-", "@"))
            and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", prompt), "invalid prompt")
    require(isinstance(params, dict) and params.keys() <= {"aspect_ratio", "resolution", "duration"},
            "unknown flags; no media uploads or batch requests")
    if "aspect_ratio" in params:
        require(params["aspect_ratio"] in ("16:9", "9:16", "1:1", "4:5", "3:2", "2:3"), "bad aspect_ratio")
    if "resolution" in params:
        allowed = ("720p", "1080p") if MODELS[model] == "video" else ("1k", "2k", "4k")
        require(params["resolution"] in allowed, "bad resolution")
    if "duration" in params:
        require(MODELS[model] == "video" and type(params["duration"]) is int
                and 4 <= params["duration"] <= 30, "bad duration")
    palette, token_sha = {}, None
    if tokens:
        doc, token_sha = read_json(tokens)
        try:
            light = doc["color"]["light"]
            for name in ("background", "text", "accent"):
                value = light[name]["$value"]["hex"]
                require(isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value),
                        "invalid token color")
                palette[name] = value
        except (KeyError, TypeError):
            raise ValueError("expected compiled tokens.json") from None
        prompt += "\nBrand palette: " + ", ".join(f"{k} {v}" for k, v in palette.items()) + "."
    info = {"protocol": PROTOCOL, "model": model, "params": params, "palette": palette,
            "request_sha256": request_sha, "tokens_sha256": token_sha,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
    info["plan_sha256"] = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()
    return info, prompt


def _cli(*args, timeout=45):
    """Keep raw account metadata, signed result URLs and CLI diagnostics out of logs."""
    binary = shutil.which("higgsfield")
    require(binary and Path(binary).suffix.lower() not in (".bat", ".cmd"),
            "native higgsfield CLI not found on PATH")
    try:
        result = subprocess.run([binary, *args, "--json"], timeout=timeout,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True, shell=False)
        return json.loads(result.stdout, parse_float=Decimal, object_pairs_hook=unique)
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        raise ValueError("Higgsfield CLI failed, timed out or returned invalid JSON") from None


def _decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("invalid credit value") from None
    require(number.is_finite() and number >= 0, "credits must be finite and nonnegative")
    return number


def _params(info):
    return [item for key, value in sorted(info["params"].items()) for item in ("--" + key, str(value))]


def quote(info):
    """Query only model and settings; never send the prompt in this step."""
    response = _cli("generate", "cost", info["model"], *_params(info))
    require(isinstance(response, dict) and not response.get("error") and not response.get("adjustments")
            and str(response.get("unit", "credits")).lower() in ("credit", "credits")
            and "currency" not in response, "unsupported quote format or units")
    values = [response[k] for k in ("credits", "cost", "total_credits", "estimated_credits") if k in response]
    require(len(values) == 1 and type(values[0]) in (str, Decimal, int), "missing or ambiguous credit quote")
    return _decimal(values[0])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("refused CDN redirect")


def _extension(header, kind):
    if kind == "image":
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if header.startswith(b"\xff\xd8\xff"):
            return "jpg"
        if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
            return "webp"
    if kind == "video" and header[4:8] == b"ftyp" and header[8:12] in (b"isom", b"mp41", b"mp42", b"avc1", b"iso6"):
        return "mp4"
    raise ValueError("unsupported result file signature")


def _download(url, target, kind):
    require(isinstance(url, str) and not re.search(r"[\\\s\x00-\x1f]", url), "invalid result URL")
    address = urlsplit(url)
    require(address.scheme == "https" and address.netloc in
            ("cdn.higgsfield.ai", "d20rwh69pn04qo.cloudfront.net"), "unapproved result host")
    opener = urllib.request.build_opener(NoRedirect())
    digest, size, header = hashlib.sha256(), 0, b""
    try:
        with tempfile.TemporaryDirectory(dir=target) as stage:
            path = Path(stage) / "media"
            with opener.open(url, timeout=60) as src, path.open("xb") as dst:
                require(src.status == 200, "provider did not return the complete file")
                length = src.headers.get("Content-Length")
                while True:
                    block = src.read(65536)
                    if not block:
                        break
                    size += len(block)
                    require(size <= MAX_BYTES, "media exceeds 128 MiB")
                    header = (header + block)[:16]
                    digest.update(block)
                    dst.write(block)
            require(size >= 16 and (length is None or str(size) == length), "incomplete media")
            filename = "result." + _extension(header, kind)
            output = target / filename
            if output.exists() or output.is_symlink():
                require(not output.is_symlink() and output.is_file()
                        and output.stat().st_size == size
                        and hashlib.sha256(output.read_bytes()).digest() == digest.digest(),
                        "different output already exists")
            else:
                output.hardlink_to(path)
    except Exception:
        raise ValueError("result download failed size, format, transport or integrity checks") from None
    return {"file": filename, "size": size, "sha256": digest.hexdigest(), "origin": address.hostname}


def _write(file, data):
    with file.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, sort_keys=True, indent=2)
        stream.write("\n")


def _now():
    return datetime.now(timezone.utc).isoformat()


def produce(info, prompt, out, *, approve=None, max_credits=None, job_id=None):
    """One dispatch per output-root/plan pair. Recovery never dispatches."""
    expected = info["plan_sha256"]
    material = {k: v for k, v in info.items() if k != "plan_sha256"}
    require(hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest() == expected
            and hashlib.sha256(prompt.encode()).hexdigest() == info["prompt_sha256"],
            "plan changed before dispatch")
    folder = Path(out) / expected
    receipt = folder / "provenance.json"
    record = folder / "dispatch.json"
    ticket = folder / "job.json"
    require(not folder.is_symlink() and not receipt.exists(), "output locked or already complete")
    if job_id is None:
        require(approve == expected, "review plan and approve its exact SHA-256")
        limit = _decimal(max_credits)
        require(not folder.exists(), "prior dispatch: use recover, not run")
        estimate = quote(info)
        require(estimate <= limit, "quote exceeds approved ceiling; nothing submitted")
        folder.mkdir(parents=True, exist_ok=False)
        _write(record, {**info, "attempted_at": _now(), "estimate_credits": str(estimate),
                        "max_estimated_credits": str(limit)})
        try:
            result = _cli("generate", "create", info["model"], "--prompt", prompt, *_params(info),
                          "--wait", timeout=660)
        except ValueError:
            raise ValueError("dispatch state unknown; check provider history and recover, never auto-retry") from None
    else:
        require(JOB_ID.fullmatch(job_id) and not record.is_symlink() and record.is_file(),
                "recover needs a UUID and an existing dispatch for this plan")
        saved, _ = read_json(record)
        require(isinstance(saved, dict) and all(saved.get(k) == v for k, v in info.items()),
                "dispatch record does not match")
        if ticket.exists():
            require(not ticket.is_symlink() and read_json(ticket)[0] == {"job_id": job_id},
                    "different recorded job ID")
        result = _cli("generate", "get", job_id)
    if isinstance(result, list):
        require(len(result) == 1, "expected exactly one output, check provider history")
        result = result[0]
    require(isinstance(result, dict), "unknown result format")
    actual = result.get("id", result.get("job_id"))
    require(isinstance(actual, str) and JOB_ID.fullmatch(actual) and result.get("job_id", actual) == actual
            and (job_id is None or actual == job_id), "missing or mismatched job ID")
    require(result.get("job_set_type", info["model"]) == info["model"] and not result.get("adjustments"),
            "unexpected model or provider adjustments")
    if job_id is None:
        _write(ticket, {"job_id": actual})
    require(result.get("status") == "completed" and not result.get("error"),
            "job not completed; inspect provider history")
    artifact = _download(result.get("result_url"), folder, MODELS[info["model"]])
    provenance = {**info, "job_id": actual, "retrieved_at": _now(), "status": "completed",
                  "dispatch_sha256": hashlib.sha256(record.read_bytes()).hexdigest(),
                  "source": "create" if job_id is None else ("recorded_job" if ticket.exists() else "operator_linked"),
                  "artifact": artifact}
    _write(receipt, provenance)
    return provenance


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "quote", "run", "recover"):
        sub = actions.add_parser(action, allow_abbrev=False)
        sub.add_argument("request", type=Path)
        sub.add_argument("--tokens", type=Path)
        if action in ("run", "recover"):
            sub.add_argument("--out", required=True, type=Path)
        if action == "run":
            sub.add_argument("--approve", required=True)
            sub.add_argument("--max-credits", required=True)
        if action == "recover":
            sub.add_argument("--job-id", required=True)
    args = parser.parse_args(argv)
    try:
        info, prompt = plan(args.request, args.tokens)
        if args.action == "plan":
            output = {**info, "cli_found": bool(shutil.which("higgsfield")), "offline": True}
        elif args.action == "quote":
            output = {**info, "estimate_credits": str(quote(info))}
        elif args.action == "run":
            output = produce(info, prompt, args.out, approve=args.approve, max_credits=args.max_credits)
        else:
            output = produce(info, prompt, args.out, job_id=args.job_id)
    except (OSError, ValueError, RecursionError) as err:
        print(f"higgsfield: {err}", file=sys.stderr)
        return 1
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
