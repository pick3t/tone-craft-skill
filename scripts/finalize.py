#!/usr/bin/env python3
"""Check an explicit delivery and move only registered scratch files to the trash."""

import argparse
import hashlib
import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from validate_spec import load, privacy, require, scan_text, validate

SCRATCH = ".tone-work"
TEMP_EXT = {".wav", ".flac", ".mp3", ".m4a", ".npy", ".npz", ".log", ".tmp", ".cache"}


def checked(root, name):
    require(
        isinstance(name, str) and name and "\\" not in name and "\0" not in name,
        "invalid relative path",
    )
    rel = Path(name)
    require(
        not rel.is_absolute() and rel.parts and ".." not in rel.parts and str(rel) == name,
        "invalid relative path",
    )
    path = root
    for component in rel.parts:
        path = path / component
        require(not path.is_symlink() and not path.is_mount(), "link or mount refused")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "regular unlinked file required")
    return path


def fingerprint(path):
    before = path.lstat()
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1 << 20), b""):
            h.update(data)
    after = path.lstat()
    require(
        (before.st_ino, before.st_dev, before.st_mtime_ns, before.st_size)
        == (after.st_ino, after.st_dev, after.st_mtime_ns, after.st_size),
        "changed while reading",
    )
    return dict(
        sha256=h.hexdigest(),
        device=after.st_dev,
        inode=after.st_ino,
        mtime=after.st_mtime_ns,
        size=after.st_size,
    )


def outputs(spec_path, readback):
    require(not any(p.is_symlink() for p in spec_path.absolute().parents), "linked task directory")
    root = spec_path.parent.resolve(strict=True)
    require(root != Path.home() and root != Path(root.anchor), "use a dedicated task directory")
    require(spec_path.name.endswith(".tone.json"), "expected NAME.tone.json")
    key = spec_path.name.removesuffix(".tone.json")
    require(bool(key.strip()) and not key.startswith("."), "empty or hidden name")
    spec = validate(load(checked(root, spec_path.name)))
    guide = checked(root, key + "_tone.md")
    text = guide.read_text(encoding="utf8")
    require(text.strip(), "empty guide")
    scan_text(text)
    keep = [spec_path.name, guide.name]
    if spec["revisions"]["readback_revision"] is not None:
        require(readback, "include the verified readback in the delivery")
    if readback:
        rb = checked(root, key + "_readback.json")
        record = load(rb)
        privacy(record)
        require(
            isinstance(record, dict)
            and record.get("revisions") == spec["revisions"]
            and spec["revisions"]["readback_revision"] is not None
            and record.get("source_sha256") == spec["identity"]["source_sha256"]
            and isinstance(record.get("checks"), dict)
            and record["checks"],
            "missing or stale readback",
        )
        checks = record["checks"]
        required = {"target", "parameters", "bypass", "routing", "default_scene", "persistence"}
        require(
            set(record) == {"revisions", "source_sha256", "checks"}
            and set(checks) == required
            and all(v in ("pass", "fail", "unverified") for v in checks.values()),
            "expected restricted readback summary",
        )
        require(
            all(v == "pass" for v in checks.values()), "incomplete readback: retain working data"
        )
        keep.append(rb.name)
    return (
        root,
        {name: fingerprint(checked(root, name)) for name in keep},
        spec["identity"]["source_sha256"],
    )


def inventory(root, names, source):
    result = {}
    for name in names:
        path = checked(root, name)
        require(
            Path(name).parts[0] == SCRATCH and path.suffix.lower() in TEMP_EXT,
            "only explicit scratch files allowed",
        )
        require(name not in result, "duplicate entry")
        item = fingerprint(path)
        require(item["sha256"] != source, "reference recording is protected")
        result[name] = item
    require(result, "no scratch files")
    return result


def run(args):
    require(not args.apply or args.accepted, "user acceptance required before cleanup")
    root, keep, source = outputs(args.spec, args.readback)
    extras = sum(p.name not in keep and p.name != SCRATCH for p in root.iterdir())
    print(
        "Verified",
        len(keep),
        "deliverables. Excluded",
        extras,
        "other entries from delivery and cleanup.",
    )
    if not args.manifest:
        require(not (args.record or args.apply), "missing manifest")
        return
    path = args.manifest
    require(
        not path.is_symlink() and not path.resolve().is_relative_to(root),
        "keep manifest outside task",
    )
    ident = root.stat()
    header = dict(version=1, root_id=[ident.st_dev, ident.st_ino], keep=keep)
    if args.record:
        items = inventory(root, args.record, source)
        with path.open("x", encoding="utf8") as fp:
            json.dump({**header, "items": items}, fp, ensure_ascii=False, indent=2)
        print("Registered", len(items), "scratch files. Nothing moved.")
        return
    data = load(path)
    require(
        isinstance(data, dict) and all(data.get(k) == v for k, v in header.items()),
        "task or delivery changed",
    )
    items = data.get("items")
    require(
        isinstance(items, dict) and inventory(root, items, source) == items, "inventory changed"
    )
    print("Reviewed", len(items), "files,", sum(v["size"] for v in items.values()), "bytes")
    if not args.apply:
        print("Dry run. Nothing moved.")
        return
    gio = shutil.which("gio")
    require(gio, "gio missing: no delete fallback")
    for name, fp in items.items():
        require(outputs(args.spec, args.readback) == (root, keep, source), "delivery changed")
        require(inventory(root, [name], source)[name] == fp, "file changed")
        subprocess.run(
            [gio, "trash", "--", str(checked(root, name))], check=True, stderr=subprocess.DEVNULL
        )
    print("Trash moves completed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--readback", action="store_true")
    parser.add_argument("--manifest", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--record", nargs="+", metavar="SCRATCH_FILE")
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--accepted", action="store_true", help="only after the user accepts the delivery"
    )
    args = parser.parse_args()
    try:
        run(args)
    except (OSError, ValueError, subprocess.SubprocessError, RecursionError) as exc:
        print(
            str(exc) if type(exc) is ValueError else "invalid input or trash operation failed",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
