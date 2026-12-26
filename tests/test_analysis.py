import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from support import ROOT, SR, args, audio, spec, tone, wav
from validate_spec import validate


class AudioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "test.wav"
        self.rng = np.random.default_rng(7)

    def test_band_limited_noise(self):
        # Fourier brick walls at known frequencies. Quantiles lie inside, not on, the walls.
        size = SR * 4
        X = np.fft.rfft(self.rng.standard_normal(size))
        hz = np.fft.rfftfreq(size, 1 / SR)
        X[(hz < 350) | (hz > 3850)] = 0
        band = np.fft.irfft(X)
        y = spec(wav(self.path, band / 10))["spectrum"]["target"]
        self.assertAlmostEqual(y["f05_hz"]["value"], 525, delta=55)
        self.assertAlmostEqual(y["f95_hz"]["value"], 3675, delta=55)
        self.assertAlmostEqual(y["mid_fraction"]["value"], 2000 / 3500, delta=0.04)
        self.assertLess(y["high_to_mid_db"]["value"], -55)

    def test_known_echo_and_independent_windows(self):
        samples = self.rng.normal(0, 0.045, SR * 9)
        delay = round(0.306 * SR)
        samples[delay:] += 0.4 * samples[:-delay].copy()
        y = spec(wav(self.path, samples))["space"]["target"]
        self.assertAlmostEqual(y["echo_ms"]["value"], 306, delta=0.05)
        self.assertGreaterEqual(y["repeat_windows"], 2)
        self.assertLess(y["echo_ms"]["confidence"], 0.5)
        self.assertIsNone(y["reverb_rt60_ms"]["value"])

    def test_short_repeated_attack_stays_a_candidate(self):
        # An attenuated second attack could be a repeat or a short delay.
        windows = np.zeros((2, SR))
        width, lag = SR // 50, round(0.080 * SR)
        attacks = self.rng.normal(0, 0.05, (2, width))
        windows[:, :width] = attacks
        windows[:, lag : lag + width] = 0.5 * attacks
        result = spec(wav(self.path, windows.ravel()))
        candidate = result["space"]["target"]["echo_ms"]
        self.assertAlmostEqual(candidate["value"], 80, delta=0.05)
        self.assertLess(candidate["confidence"], 0.5)
        self.assertIsNone(result["scenes"][0]["first_echo_ms"]["value"])

    def test_one_phrase_is_not_replication(self):
        x = self.rng.normal(0, 0.05, SR * 8)
        x[SR // 5 : 4 * SR] += 0.5 * x[: 4 * SR - SR // 5].copy()
        t, score, votes = audio.echo(x[:, None])
        self.assertEqual((t, score, votes), (None, None, 1))

    def test_stereo_and_antiphase(self):
        t = np.arange(SR) / SR
        m = 0.2 * np.sin(2 * np.pi * 440 * t)
        side = 0.1 * np.cos(2 * np.pi * 660 * t)
        y = spec(wav(self.path, np.c_[m + side, m - side]))["space"]["target"]["selected"]
        self.assertAlmostEqual(y["side_mid_db"]["value"], -6.0206, places=3)
        self.assertAlmostEqual(y["lr_correlation"]["value"], 0.6, places=4)
        z = spec(wav(self.path, np.c_[m, -m]))
        self.assertEqual(z["space"]["target"]["mix"]["lr_correlation"]["value"], -1)
        self.assertIsNone(z["space"]["target"]["selected"]["side_mid_db"]["value"])
        self.assertAlmostEqual(z["spectrum"]["target"]["f95_hz"]["value"], 440, delta=14)

    def test_harmonics_crest_and_mono(self):
        y = spec(tone(self.path, 3 * SR), isolated=True)
        self.assertEqual(y["identity"]["analysis_source"], "isolated")
        self.assertAlmostEqual(
            y["drive"]["target"]["harmonic_ratio_db"]["value"], -12.04, delta=0.5
        )
        self.assertIsNone(y["space"]["target"]["echo_ms"]["value"])
        self.assertIsNone(y["space"]["target"]["mix"]["lr_correlation"]["value"])
        self.assertAlmostEqual(y["dynamics"]["target"]["rms_dbfs"]["value"], -16.73, delta=0.1)

    def test_silence_is_unknown(self):
        y = spec(wav(self.path, np.zeros(SR)))
        self.assertIsNone(y["dynamics"]["target"]["crest_db"]["value"])
        self.assertIsNone(y["spectrum"]["target"]["f95_hz"]["value"])
        json.dumps(y, allow_nan=False)

    def test_cli_audio_formats_trim_and_exclusive_create(self):
        tone(self.path, 2 * SR)
        for ext, codec in [("wav", None), ("mp3", "libmp3lame"), ("m4a", "aac")]:
            path = self.path.with_suffix("." + ext)
            if codec:
                sp.run(
                    ["ffmpeg", "-v", "error", "-i", self.path, "-ar", "48000", "-c:a", codec, path],
                    check=True,
                )
            out = path.with_suffix("." + ext + ".json")
            command = [
                sys.executable,
                "-B",
                ROOT / "scripts/analyze_tone.py",
                path,
                "--start",
                "00:00.25",
                "--end",
                "1.25",
                "--separation",
                "off",
                "-o",
                out,
            ]
            sp.run(command, capture_output=True, check=True)
            raw = out.read_bytes()
            y = validate(json.loads(raw))
            self.assertEqual((y["segments"][0]["start_s"], y["segments"][0]["end_s"]), (0.25, 1.25))
            self.assertEqual(y["identity"]["analysis_rate_hz"], SR)
            self.assertNotIn(str(path).encode(), raw)
            self.assertAlmostEqual(y["spectrum"]["target"]["f05_hz"]["value"], 440, delta=20)
            self.assertNotEqual(sp.run(command, capture_output=True).returncode, 0)
            self.assertEqual(out.read_bytes(), raw)

    def test_invalid_interval(self):
        tone(self.path)
        for start, end in [(1, 0.5), (5, 6), (0, 0.05)]:
            with self.assertRaises(ValueError):
                spec(self.path, start=start, end=end)

    def test_backend_missing_and_offline_guard(self):
        x = np.zeros((SR, 1))
        with (
            mock.patch.object(audio.importlib.util, "find_spec", return_value=None),
            mock.patch.object(audio.shutil, "which", return_value=None),
        ):
            self.assertEqual(
                audio.separate(args(self.path, separation="auto"), x)[1], "unavailable"
            )
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(audio.importlib.util, "find_spec", return_value=True),
            mock.patch.object(audio.sp, "run") as starter,
        ):
            self.assertEqual(
                audio.separate(args(self.path, separation="auto"), x)[1], "no_local_model"
            )
            starter.assert_not_called()

    def test_local_backend_failure_is_nonfatal(self):
        (self.root / "htdemucs_6s.yaml").write_text("synthetic")
        a = args(self.path, separation="auto", repo=self.root)
        with (
            mock.patch.object(audio.importlib.util, "find_spec", return_value=True),
            mock.patch.object(
                audio.sp, "run", side_effect=[None, sp.CalledProcessError(1, "worker")]
            ) as runner,
        ):
            x = np.zeros((SR, 1))
            self.assertEqual(audio.separate(a, x)[1], "failed")
            self.assertIn("--repo", runner.call_args.args[0])
            self.assertIn("cpu", runner.call_args.args[0])
            self.assertIn("rescale", runner.call_args.args[0])

    def test_six_stems_and_misaligned_rejection(self):
        stems = self.root / "stems"
        stems.mkdir()
        guitar = self.rng.normal(0, 0.05, SR)
        other = self.rng.normal(0, 0.04, SR)
        wav(self.path, guitar + other)
        for name in audio.STEMS:
            x = guitar if name == "guitar" else other if name == "other" else np.zeros(SR)
            wav(stems / (name + ".wav"), x)

        def run():
            return spec(self.path, separation="auto", stems=stems)

        y = run()
        self.assertEqual(y["identity"]["analysis_source"], "guitar_estimate")
        self.assertLess(y["space"]["target"]["reconstruction_error_db"]["value"], -55)
        wav(stems / "other.wav", np.roll(other, 512))
        self.assertEqual(run()["identity"]["analysis_source"], "mix")
        wav(stems / "guitar.wav", guitar[:-2])
        self.assertEqual(run()["identity"]["separation"], "rejected")
