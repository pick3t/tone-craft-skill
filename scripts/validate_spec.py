#!/usr/bin/env python3
"""Offline schema, provenance and data-minimization gates for Tone Craft."""

import argparse
import ipaddress
import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "references/tone-spec.schema.json").read_text(encoding="utf8"))
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)

# Scan decoded values and property names, never echo sensitive data into diagnostics.
MARKERS = {
    "personal path": r"""(?i)(?:\b[a-z]:[/\\]|\\\\[\w.-]+\\|file:/{2}|/(?:home|users|root|vol(?:ume)?\d+|media|mnt|private/var|var/folders|run/user|srv)/|[~]/[\w.])""",
    "hardware address": r"(?i)(?<![a-f\d])(?:[a-f\d]{2}[:-]){5}[a-f\d]{2}(?![a-f\d])|(?<![a-f\d])(?:[a-f\d]{4}\.){2}[a-f\d]{4}(?![a-f\d])",
    "serial": r"""(?i)(?:\b(?:device[ _-]?)?(?:serial(?:[ _-]?(?:number|no|id))?|s/n|sn)\b|序列号|机身编号)\s*["']?\s*(?:[:=#：-]|\s+)\s*["']?[a-z\d_-]{3,}|\b(?:qc|ndsp)[-_]?[a-z\d]{8,}\b""",
    "credential": r"""(?ix)
       (?:access[_ -]?token|refresh[_ -]?token|api[_ -]?key|token|secret|password|passwd|authorization|密钥|口令|密码)
       \s*["']?\s*[:=：]\s*["']?[^\s"',{}]{3,}
       |\bbearer\s+[a-z\d._~+/-]{6,}|://[^/\s:@]+:[^/\s@]+@
       |\b(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-|AKIA)[a-z\d_-]{10,}
       |-----BEGIN\s+(?:\w+\s+)?PRIVATE\s+KEY-----|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{6,}
    """,
}
KEY = re.compile(
    r"(?i)^(?:serial(?:number|no|id)?|deviceserial(?:number)?|sn|mac(?:address)?|(?:api|private)key|(?:auth|access|refresh)?token|password|passwd|(?:client)?secret|authorization|凭据|序列号|密码|密钥)$"
)
IP = re.compile(
    r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])|(?<![\w:])(?:[a-fA-F0-9]{0,4}:){2,7}[a-fA-F0-9]{0,4}(?![\w:])"
)
RULES = [(name, re.compile(pattern)) for name, pattern in MARKERS.items()]


def normalized(value):
    return unicodedata.normalize("NFKC", unquote(unquote(value))).replace("\u200b", "")


def scan_text(text):
    text = normalized(text)
    for label, pattern in RULES:
        if pattern.search(text):
            raise ValueError("privacy: " + label)
    for m in IP.finditer(text):
        # A Python stepped slice can have the same spelling as the IPv6 wildcard.
        if m.group() == ":" * 2 and text[max(0, m.start() - 1) : m.start()] == "[":
            continue
        try:
            address = ipaddress.ip_address(m.group())
        except ValueError:
            continue
        if not address.is_global:
            raise ValueError("privacy: non-public network address")


def privacy(item):
    if isinstance(item, dict):
        for key, val in item.items():
            clean = normalized(key)
            if KEY.fullmatch(re.sub(r"[\s_-]", "", clean)):
                raise ValueError("privacy: forbidden key")
            scan_text(clean)
            privacy(val)
    elif isinstance(item, list):
        for part in item:
            privacy(part)
    elif isinstance(item, str):
        scan_text(item)
        if normalized(item).lstrip().startswith(("/", "\\\\")):
            raise ValueError("privacy: absolute path")
    elif isinstance(item, float) and not math.isfinite(item):
        raise ValueError("nonfinite number")


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON property")
        result[k] = v
    return result


def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"), object_pairs_hook=unique)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def by_id(items):
    index = {row["id"]: row for row in items}
    require(len(index) == len(items), "duplicate ID")
    return index


def validate(spec):
    privacy(spec)
    error = next(VALIDATOR.iter_errors(spec), None)
    if error:
        # Avoid unknown properties or invalid values leaking through JSON Schema messages.
        location = ".".join(
            str(x) for x in error.absolute_path if x in SCHEMA["properties"] or isinstance(x, int)
        )
        raise ValueError(f"schema {error.validator} at {location or 'root'}")
    segments = by_id(spec["segments"])
    by_id(spec["scenes"])
    evidence = by_id(spec["evidence"])
    source_hash = spec["identity"]["source_sha256"]
    audio_evidence = set()
    active = set()
    done = set()

    def trace(key):
        require(key in evidence, "unresolved evidence reference")
        require(key not in active, "circular provenance")
        if key in done:
            return
        active.add(key)
        row = evidence[key]
        if row["kind"] in ("source", "document"):
            require(row.get("source_ref") and not row["parents"], "source citation required")
        else:
            require(row["parents"], "derived evidence needs parents")
        for parent in row["parents"]:
            trace(parent)
        if (
            row["kind"] == "source" and row["source_ref"] == source_hash
        ) or audio_evidence.intersection(row["parents"]):
            audio_evidence.add(key)
        if row["kind"] == "measurement":
            require(key in audio_evidence, "measurement detached from audio source")
        active.remove(key)
        done.add(key)

    for key in evidence:
        trace(key)
    sha = source_hash
    require(
        any(e["kind"] == "source" and e["source_ref"] == sha for e in evidence.values()),
        "missing source fingerprint",
    )

    analysis_source = spec["identity"]["analysis_source"]
    status = spec["identity"]["separation"]
    expected = (
        "isolated"
        if status == "not_needed"
        else "guitar_estimate"
        if status in ("demucs", "supplied")
        else "mix"
    )
    require(analysis_source == expected, "inconsistent separation domain")

    def walk(obj):
        if isinstance(obj, list):
            for part in obj:
                walk(part)
        if not isinstance(obj, dict):
            return
        if isinstance(obj.get("provenance"), list):
            for key in obj["provenance"]:
                trace(key)
        if isinstance(obj.get("range"), list) and "value" in obj:
            lo, hi = obj["range"]
            require(lo <= obj["value"] <= hi, "outside declared range")
        for val in obj.values():
            walk(val)

    walk(spec)
    for segment in segments.values():
        require(audio_evidence.intersection(segment["provenance"]), "segment detached from source")
        require(segment["start_s"] < segment["end_s"], "empty or reversed time window")
        if "bars" in segment:
            require(segment["bars"][0] <= segment["bars"][1], "reversed bars")
    for section in ("spectrum", "dynamics", "drive", "space"):
        require(spec[section].keys() == segments.keys(), "mismatched sections")
    for sid in segments:
        space = spec["space"][sid]
        if space["echo_ms"]["value"] is not None:
            require(
                space["repeat_windows"] >= 2
                or all(evidence[x]["kind"] != "inference" for x in space["echo_ms"]["provenance"]),
                "unreplicated echo candidate",
            )
        low, high = (spec["spectrum"][sid][f]["value"] for f in ("f05_hz", "f95_hz"))
        if low is not None and high is not None:
            require(
                low <= high <= spec["identity"]["analysis_rate_hz"] / 2, "invalid quantile order"
            )
        if spec["identity"]["channels"] == 1:
            for domain in ("mix", "selected"):
                require(
                    all(v["value"] is None for v in spec["space"][sid][domain].values()),
                    "mono has no stereo measurement",
                )
    require(
        set().union(*(s["segments"] for s in spec["scenes"])) == set(segments),
        "incomplete scene mapping",
    )
    require({a["segment"] for a in spec["acceptance"]} == set(segments), "missing acceptance test")
    r = spec["revisions"]
    built = r["build_revision"]
    if built is None:
        require(
            r["built_from_spec_revision"] is None and r["readback_revision"] is None,
            "missing build",
        )
    else:
        require(r["built_from_spec_revision"] == r["spec_revision"], "stale build")
        require(r["readback_revision"] in (None, built), "stale readback")
    return spec


def audit_tree(folder):
    """Reject unexpected files even if ignored by Git. Only repository metadata is excluded."""
    import yaml

    count = 0
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if rel.parts[0] == ".git":
            continue
        require(not path.is_symlink(), "link in package")
        if path.is_dir():
            continue
        allowed = rel.as_posix() in (
            ".gitignore",
            "README.md",
            "SKILL.md",
            "agents/openai.yaml",
            "requirements.txt",
            "requirements-separation.txt",
            "references/tone-spec.schema.json",
        )
        allowed |= rel.parts[0] == "references" and path.suffix == ".md"
        allowed |= (
            len(rel.parts) == 2 and rel.parts[0] in ("scripts", "tests") and path.suffix == ".py"
        )
        require(allowed and path.is_file(), "unexpected package file")
        scan_text(str(rel))
        content = path.read_text(encoding="utf8")
        require(
            "\x00" not in content and not re.search(r"[A-Za-z0-9+/=]{256,}", content),
            "binary or embedded asset",
        )
        try:
            scan_text(content)
            if path.suffix == ".json":
                privacy(load(path))
            if path.suffix == ".yaml":
                privacy(yaml.safe_load(content))
        except ValueError as exc:
            raise ValueError(f"item {count + 1}: {exc}") from None
        count += 1
    return count


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("spec", type=Path, nargs="?")
    group.add_argument("--scan-tree", type=Path)
    a = p.parse_args()
    try:
        if a.scan_tree:
            require((a.scan_tree / "SKILL.md").is_file(), "missing package entry")
            print("Checked", audit_tree(a.scan_tree), "source files")
        else:
            validate(load(a.spec))
            print("Tone Spec 1.0 OK (structure and traceability only)")
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        print(
            str(exc) if type(exc) is ValueError else "invalid or inaccessible input",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
