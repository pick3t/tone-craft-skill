import argparse
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import spec, tone, finalize


class CleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            cls.data = spec(tone(Path(td) / "tone.wav"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.job = base / "task"
        self.work = self.job / ".tone-work"
        self.work.mkdir(parents=True)
        self.ref = tone(self.job / "original.wav")
        self.spec = self.job / "demo.tone.json"
        self.spec.write_text(json.dumps(self.data))
        self.guide = self.job / "demo_tone.md"
        self.guide.write_text("Play one note and mute.")
        self.item = self.work / "stem.wav"
        self.item.write_bytes(b"fixture")
        self.unknown = self.work / "user.wav"
        self.unknown.write_bytes(b"user material")
        self.listfile = base / "manifest.json"
        self.rel = ".tone-work/stem.wav"
        self.runner = mock.patch.object(finalize.subprocess, "run").start()
        self.addCleanup(mock.patch.stopall)
        self.gio = mock.patch.object(finalize.shutil, "which", return_value="gio").start()

    def go(self, **kw):
        settings = dict(
            manifest=self.listfile,
            spec=self.spec,
            readback=False,
            record=None,
            apply=False,
            accepted=False,
        )
        with contextlib.redirect_stdout(io.StringIO()):
            finalize.run(argparse.Namespace(**{**settings, **kw}))

    def register(self):
        self.go(record=[self.rel])

    def test_confirmation_and_only_registered(self):
        self.register()
        self.go()
        with self.assertRaises(ValueError):
            self.go(apply=True)
        self.runner.assert_not_called()
        self.go(apply=True, accepted=True)
        self.runner.assert_called_once_with(
            ["gio", "trash", "--", str(self.item)], check=True, stderr=subprocess.DEVNULL
        )
        self.assertTrue(all(f.exists() for f in (self.unknown, self.guide, self.spec, self.ref)))

    def test_unknown_files_protected(self):
        self.register()
        (self.work / "added.wav").write_bytes(b"later")
        self.go(apply=True, accepted=True)
        self.assertEqual(self.runner.call_count, 1)
        self.assertEqual(self.runner.call_args.args[0][-1], str(self.item))

    def test_invalid_targets(self):
        copy = self.work / "copy.wav"
        copy.write_bytes(self.ref.read_bytes())
        for name in [
            "demo.tone.json",
            "demo_tone.md",
            "original.wav",
            ".tone-work",
            ".tone-work/../original.wav",
            ".tone-work/copy.wav",
            str(self.item),
            "./.tone-work/stem.wav",
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.go(record=[name])
        self.runner.assert_not_called()

    def test_changed_scratch_or_replaced_same_bytes(self):
        self.register()
        self.item.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.go(accepted=True, apply=True)
        save = self.item.rename(self.work / "old.wav")
        self.item.write_bytes(b"fixture")
        self.assertTrue(save.exists())
        with self.assertRaises(ValueError):
            self.go(accepted=True, apply=True)
        self.runner.assert_not_called()

    def test_changed_deliverable_and_missing_tools(self):
        self.register()
        self.gio.return_value = None
        with self.assertRaisesRegex(ValueError, "gio missing"):
            self.go(accepted=True, apply=True)
        self.guide.write_text("user edits")
        with self.assertRaisesRegex(ValueError, "delivery changed"):
            self.go(accepted=True, apply=True)
        self.runner.assert_not_called()

    def test_links_and_manifest_inside_task(self):
        for link in ["symlink", "hard"]:
            sock = self.work / "alias.wav"
            if link == "symlink":
                sock.symlink_to(self.unknown)
            else:
                os.link(self.unknown, sock)
            with self.assertRaises(ValueError):
                self.go(record=[".tone-work/alias.wav"])
            sock.unlink()
        with self.assertRaises(ValueError):
            self.go(record=[self.rel], manifest=self.work / "manifest.json")
        self.register()
        self.item.unlink()
        self.item.symlink_to(self.unknown)
        with self.assertRaises(ValueError):
            self.go(accepted=True, apply=True)
        self.runner.assert_not_called()

    def test_all_checks_before_any_moves(self):
        second = self.work / "second.npy"
        second.write_bytes(b"cache")
        self.go(record=[self.rel, ".tone-work/second.npy"])
        second.write_bytes(b"edit")
        with self.assertRaises(ValueError):
            self.go(accepted=True, apply=True)
        self.runner.assert_not_called()

    def test_failure_stops_queue(self):
        (self.work / "second.npy").write_bytes(b"cache")
        self.go(record=[self.rel, ".tone-work/second.npy"])
        self.runner.side_effect = subprocess.CalledProcessError(1, "gio")
        with self.assertRaises(subprocess.CalledProcessError):
            self.go(accepted=True, apply=True)
        self.assertEqual(self.runner.call_count, 1)

    def test_readback_and_dry_run(self):
        data = json.loads(self.spec.read_text())
        data["revisions"].update(build_revision=1, built_from_spec_revision=1, readback_revision=1)
        self.spec.write_text(json.dumps(data))
        rb = self.job / "demo_readback.json"
        record = {
            "revisions": data["revisions"],
            "source_sha256": data["identity"]["source_sha256"],
            "checks": {
                k: "pass"
                for k in (
                    "target",
                    "parameters",
                    "bypass",
                    "routing",
                    "default_scene",
                    "persistence",
                )
            },
        }
        rb.write_text(json.dumps(record))
        self.go(readback=True, manifest=None)
        with self.assertRaises(ValueError):
            self.go(manifest=None)
        for field in record["checks"]:
            record["checks"][field] = "unverified"
            rb.write_text(json.dumps(record))
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.go(readback=True, manifest=None)
            record["checks"][field] = "pass"
        record["revisions"]["readback_revision"] = 2
        rb.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            self.go(readback=True, manifest=None)
        self.runner.assert_not_called()
