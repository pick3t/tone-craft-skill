import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from support import ROOT, spec, tone
from validate_spec import audit_tree, load, privacy, validate


def forbidden_examples():
    # Build intentionally invalid strings in memory. Never commit a complete identifier.
    return [
        ".".join(map(str, [10, 5, 8, 9])),
        ".".join(map(str, [172, 27, 4, 6])),
        ".".join(map(str, [192, 168, 4, 12])),
        ":".join(["fd00", "", "abc"]),
        ":".join(["af", "29", "bb", "7c", "ed", "21"]),
        "-".join(["af", "29", "bb", "7c", "ed", "21"]),
        "/" + "/".join(["home", "demo", "song"]),
        "/" + "/".join(["mnt", "z", "Users", "demo"]),
        "Z" + ":" + "\\".join(["", "Users", "demo", "song"]),
        "file" + ":///" + "Users/" + "person",
        "%2F" + "home%2F" + "someone",
        "\\" * 2 + "storage" + "\\" + "share",
        "S/N" + "=" + "X" * 12,
        "serial" + " " + "number" + " : " + "Y" * 10,
        "设备序列号" + "：" + "0" * 10,
        "Bearer" + " " + "x" * 20,
        "gh" + "p_" + "a" * 36,
        "sk" + "-" + "b" * 29,
        "api" + "_" + "key" + "=" + "c" * 20,
        "https" + ":" + "/" * 2 + "login" + ":" + "x" * 10 + "@" + "example.invalid",
        "-----" + "BEGIN " + "PRIVATE KEY" + "-----",
    ]


class SpecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            cls.base = spec(tone(Path(folder) / "tone.wav"))

    def setUp(self):
        self.data = copy.deepcopy(self.base)

    def test_all_required(self):
        for key in self.base:
            y = copy.deepcopy(self.base)
            del y[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(y)

    def test_privacy_in_nested_data(self):
        for n, value in enumerate(forbidden_examples()):
            self.data["evidence"][0]["notes"] = "ref " + value
            with self.subTest(example=n), self.assertRaisesRegex(ValueError, "privacy"):
                validate(self.data)
        for key in [
            "serial_number",
            "MacAddress",
            "password",
            "api_key",
            "refresh-token",
            "deviceSerialNumber",
        ]:
            with self.assertRaisesRegex(ValueError, "privacy"):
                privacy([{key: "redacted"}])

    def test_reject_unreferenced_sources_and_cycles(self):
        for parents in [["missing"], ["analysis"], [], ["candidate"]]:
            self.data["evidence"][2]["parents"] = parents
            with self.assertRaises(ValueError):
                validate(self.data)
        self.data["evidence"][2]["parents"] = ["source"]
        self.data["identity"]["source_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_duplicate_ids_and_dangling_refs(self):
        for name in ["segments", "scenes", "evidence"]:
            y = copy.deepcopy(self.base)
            y[name].append(y[name][0])
            with self.assertRaises(ValueError):
                validate(y)
        for name in ["spectrum", "dynamics", "space", "drive"]:
            y = copy.deepcopy(self.base)
            y[name]["unmatched"] = y[name].pop("target")
            with self.assertRaises(ValueError):
                validate(y)
        self.data["acceptance"][0]["segment"] = "unmatched"
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_units_null_bounds_and_finite(self):
        for change in [
            dict(unit="ms"),
            dict(value=float("nan")),
            dict(confidence=2),
            dict(range=[3, 1]),
            dict(value=None, confidence=0.5),
            dict(provenance=["bad"]),
        ]:
            y = copy.deepcopy(self.base)
            y["spectrum"]["target"]["f05_hz"].update(change)
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                validate(y)

    def test_source_domain_and_detached_measurement(self):
        self.data["identity"]["analysis_source"] = "guitar_estimate"
        with self.assertRaisesRegex(ValueError, "domain"):
            validate(self.data)
        self.data["identity"]["analysis_source"] = "mix"
        self.data["evidence"].append(
            dict(
                id="article",
                kind="document",
                source_ref="interview",
                method="published remarks",
                parents=[],
            )
        )
        self.data["evidence"][2]["parents"] = ["article"]
        with self.assertRaisesRegex(ValueError, "detached"):
            validate(self.data)

    def test_unreplicated_echo_is_not_an_observation(self):
        self.data["space"]["target"]["echo_ms"].update(value=160, confidence=0.3)
        with self.assertRaisesRegex(ValueError, "unreplicated"):
            validate(self.data)

    def test_mono_and_disconnected_scene(self):
        self.data["space"]["target"]["mix"]["lr_correlation"].update(value=0.5, confidence=0.8)
        with self.assertRaisesRegex(ValueError, "mono"):
            validate(self.data)
        other = copy.deepcopy(self.base)
        other["scenes"][0]["segments"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "scene"):
            validate(other)

    def test_profiles_and_staleness(self):
        self.data["rig_profile"] = dict(monitor="frfr", channels=2, cabinet="simulated")
        self.data["evidence"].append(
            dict(id="player", kind="preference", method="listening", parents=["intent"])
        )
        self.data["player_profile"] = dict(preferences=["longer tails"], provenance=["player"])
        r = self.data["revisions"]
        r.update(build_revision=3, built_from_spec_revision=1, readback_revision=3)
        validate(self.data)
        for change in [dict(spec_revision=2), dict(readback_revision=2), dict(build_revision=None)]:
            y = copy.deepcopy(self.data)
            y["revisions"].update(change)
            with self.assertRaises(ValueError):
                validate(y)

    def test_cli_no_echo_and_strict_json(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "spec.json"
            f.write_text('{"title":0,"title":1}')
            with self.assertRaises(ValueError):
                load(f)
            invalid_value = forbidden_examples()[16]
            self.data["identity"]["recording"] = invalid_value
            f.write_text(json.dumps(self.data))
            proc = subprocess.run(
                [sys.executable, "-B", ROOT / "scripts/validate_spec.py", f],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn(invalid_value, proc.stdout + proc.stderr)
            self.assertNotIn(folder, proc.stdout + proc.stderr)

    def test_source_package_rejects_stray_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "SKILL.md").write_text("synthetic")
            self.assertEqual(audit_tree(root), 1)
            (root / "tmp.wav").write_bytes(b"")
            with self.assertRaises(ValueError):
                audit_tree(root)

    def test_discoverability_and_incident_expiry(self):
        text = (ROOT / "SKILL.md").read_text()
        for file in [ROOT / "SKILL.md", *(ROOT / "references").rglob("*.md")]:
            for name in re.findall(r"\]\(([^)]+)\)", file.read_text()):
                self.assertTrue((file.parent / name).is_file(), name)
        self.assertNotIn("0.6.0", text)
        self.assertIn(
            "$tone-craft-skill",
            yaml.safe_load((ROOT / "agents/openai.yaml").read_text())["interface"][
                "default_prompt"
            ],
        )
        versions = {
            "0.6.0-patchbay-pid.md": ["0.6.0", "0.6.1"],
            "windows-wsl2-network.md": ["0.6.0"],
        }
        records = list((ROOT / "references/troubleshooting/qc-mcp").glob("*.md"))
        self.assertEqual({f.name for f in records}, set(versions))
        for f in records:
            record = yaml.safe_load(f.read_text().split("---", 2)[1])
            self.assertEqual(record["observed_versions"], versions[f.name])
            self.assertIsNone(record["fixed_in"])
            self.assertEqual(record["status"], "historical")
            self.assertTrue(record["requires_symptom_match"])
            self.assertEqual(record["default_action"], "diagnose_only")
