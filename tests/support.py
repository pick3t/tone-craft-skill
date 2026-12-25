"""Synthetic fixtures only. Keep temporary recordings outside the repository."""

import argparse
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyze_tone as audio
import finalize as finalize

SR = audio.SR


def wav(path, signal, rate=SR):
    x = np.asarray(signal)
    peak = np.max(np.abs(x))
    if peak >= 1:
        raise ValueError("fixture clips")
    with wave.open(str(path), "wb") as f:
        f.setparams((1 if x.ndim == 1 else x.shape[1], 2, rate, len(x), "NONE", ""))
        f.writeframes(np.rint(x * 32767).astype("<i2").tobytes())
    return path


def tone(path, n=SR):
    t = np.arange(n) / SR
    return wav(path, 0.2 * np.sin(2 * np.pi * 440 * t) + 0.05 * np.sin(2 * np.pi * 880 * t))


def args(path, **changes):
    params = dict(
        input=path,
        start=0.0,
        end=None,
        role="lead",
        title="Synthetic",
        recording="test",
        isolated=False,
        stems=None,
        separation="off",
        repo=None,
    )
    return argparse.Namespace(**{**params, **changes})


def spec(path, **changes):
    return audio.analyze(args(path, **changes))
