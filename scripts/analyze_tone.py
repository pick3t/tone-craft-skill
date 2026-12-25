#!/usr/bin/env python3
"""Measure local audio. No hardware, remote media, or implicit model downloads."""

import argparse
import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path

import numpy as np

try:
    from scipy import fft
except ImportError:
    from numpy import fft

from validate_spec import validate

SR = 44100
STEMS = ("drums", "bass", "other", "vocals", "guitar", "piano")
FORMATS = {
    ".wav": "wav",
    ".mp3": "mp3",
    ".m4a": "mov",
    ".flac": "flac",
    ".aiff": "aiff",
    ".ogg": "ogg",
}
BINS = 4096


def seconds(s):
    try:
        parts = [float(t) for t in s.split(":")]
        if (
            not 1 <= len(parts) <= 3
            or any(t < 0 or not math.isfinite(t) for t in parts)
            or any(t >= 60 for t in parts[1:])
        ):
            raise ValueError
        return sum(n * 60**i for i, n in enumerate(reversed(parts)))
    except ValueError:
        raise argparse.ArgumentTypeError("expected nonnegative seconds or HH:MM:SS") from None


def input_args(path):
    if path.suffix.lower() not in FORMATS or not path.is_file():
        raise ValueError("expected a supported local audio file")
    return [
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        FORMATS[path.suffix.lower()],
        "-i",
        str(path.resolve()),
    ]


def probe(path):
    cmd = [
        "ffprobe",
        *input_args(path),
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=channels,sample_rate",
        "-of",
        "json",
    ]
    streams = json.loads(sp.check_output(cmd, stderr=sp.DEVNULL))["streams"]
    if not streams or streams[0]["channels"] not in (1, 2):
        raise ValueError("select a mono or stereo track first")
    return streams[0]["channels"], int(streams[0]["sample_rate"])


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decode(path, start, end):
    channels, rate = probe(path)
    # Apply trim on a common sample clock, after decoder delay and resampling.
    filters = f"aresample={SR},atrim=start_sample={round(start * SR)}"
    if end is not None:
        filters += f":end_sample={round(end * SR)}"
    data = sp.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-xerror",
            *input_args(path),
            "-map",
            "0:a:0",
            "-af",
            filters,
            "-f",
            "f32le",
            "pipe:1",
        ],
        stderr=sp.DEVNULL,
    )
    x = np.frombuffer(data, dtype="<f4").reshape(-1, channels)
    if len(x) < SR // 4 or not np.isfinite(x).all():
        raise ValueError("empty, nonfinite or too short (minimum 250 ms)")
    return x, rate


def power(x):
    return float(np.mean(x * x, dtype=np.float64))


def ratio_db(a, b=1.0):
    return 10 * math.log10(a / b) if min(a, b) > 1e-20 else None


def measure(value, unit, source="analysis", confidence=0.95):
    if value is not None and not math.isfinite(value):
        value = None
    return dict(
        value=None if value is None else round(float(value), 6),
        unit=unit,
        range=None,
        confidence=confidence if value is not None else 0,
        provenance=[source],
    )


def stereo(x, source):
    corr = sm = None
    if x.shape[1] == 2:
        left, right = x.T
        m = (left + right) * 0.5
        side = (left - right) * 0.5
        sm = ratio_db(power(side), power(m))
        l = left - left.mean(dtype=np.float64)
        r = right - right.mean(dtype=np.float64)
        denom = math.sqrt(power(l) * power(r))
        if denom > 1e-15:
            corr = np.clip(np.mean(l * r, dtype=np.float64) / denom, -1.0, 1.0)
    return dict(
        side_mid_db=measure(sm, "dB", source), lr_correlation=measure(corr, "ratio", source)
    )


def spectral(x):
    window = np.hanning(BINS).astype("f")
    freq = fft.rfftfreq(BINS, 1 / SR)
    region = (freq >= 100) & (freq <= 12000)
    total = np.zeros(len(freq))
    harmonics = []
    # Average powers, not L+R amplitudes. Bounded FFT batches keep long takes tractable.
    frames = np.lib.stride_tricks.sliding_window_view(x, BINS, axis=0)[:: BINS // 2]
    gate = max(1e-10, power(x) * 0.1)
    for j in range(0, len(frames), 64):
        batch = frames[j : j + 64]
        y = fft.rfft(batch * window, axis=-1)
        p = np.mean(y.real**2 + y.imag**2, axis=1)
        total += p.sum(axis=0, dtype=np.float64)
        for row, level in zip(p[::3], np.mean(batch[::3] ** 2, axis=(1, 2)), strict=True):
            if level < gate:
                continue
            fundamental = int(np.argmax(row[8:94])) + 8
            # Refine fractional bin to keep high harmonics inside their windows.
            a, b, c = np.log(row[fundamental - 1 : fundamental + 2].astype(float) + 1e-20)
            f = fundamental + np.clip(0.5 * (a - c) / (a - 2 * b + c + 1e-12), -0.5, 0.5)
            centers = np.rint(f * np.arange(1, 9)).astype(int)
            energies = np.array([row[k - 2 : k + 3].sum() for k in centers])
            band = row[7:840].sum()
            if band > 0 and energies.sum() >= band * 0.75 and energies[0] >= band * 0.25:
                value = ratio_db(float(energies[1:].sum()), float(energies[0]))
                if value is not None:
                    harmonics.append(value)
    cumulative = total[region].cumsum()

    def quantile(q):
        if cumulative[-1] < 1e-13:
            return None
        return freq[region][np.searchsorted(cumulative, q * cumulative[-1])]

    def band(lo, hi):
        return total[(freq >= lo) & (freq < hi)].sum()

    mid = band(500, 2500)
    spectrum = dict(
        f05_hz=measure(quantile(0.05), "Hz"),
        f95_hz=measure(quantile(0.95), "Hz"),
        mid_fraction=measure(mid / cumulative[-1] if cumulative[-1] > 1e-13 else None, "ratio"),
        high_to_mid_db=measure(ratio_db(band(6000, 12000), mid), "dB"),
        low_to_mid_db=measure(ratio_db(band(100, 500), mid), "dB"),
    )
    drive = dict(
        harmonic_ratio_db=measure(
            np.median(harmonics) if len(harmonics) >= 3 else None, "dB", "candidate", 0.35
        ),
        eligible_windows=len(harmonics),
        character="unknown",
        provenance=["candidate"],
    )
    return spectrum, drive


def dynamics(x):
    rms2 = power(x)
    peak = float(abs(x).max()) ** 2
    hop = SR // 100
    levels = np.mean(
        x[: len(x) // hop * hop].reshape(-1, hop, x.shape[1]) ** 2, axis=(1, 2), dtype=np.float64
    )
    chunks = x[: len(x) // (hop * 10) * (hop * 10)].reshape(-1, hop * 10, x.shape[1])
    avg = np.mean(chunks**2, axis=(1, 2), dtype=np.float64)
    active = avg > max(1e-15, avg.max() * 0.001)
    crests = 10 * np.log10(np.max(abs(chunks), axis=(1, 2))[active] ** 2 / avg[active])
    # Isolated attacks only. A late drop is a descriptor, never an RT60 estimate.
    hits = []
    last = -20
    for n in range(6, len(levels) - 13):
        if n - last < 16 or levels[n] < max(1e-12, levels.max() * 0.005):
            continue
        if levels[n] != np.max(levels[n - 2 : n + 3]) or levels[n] < 4 * np.mean(
            levels[n - 6 : n - 2]
        ):
            continue
        value = ratio_db(levels[n], levels[n + 7 : n + 13].mean())
        if value is not None:
            hits.append(value)
            last = n
    drop = None
    if levels.max() > 1e-12:
        point = np.where(levels >= levels.max() * 0.25)[0][-1]
        below = np.flatnonzero(levels[point:] < levels[point] * 0.01)
        if (
            len(below)
            and below[0] >= 4
            and np.all(levels[point + below[0] :] < levels[point] * 0.02)
        ):
            drop = 10 * below[0]
    return dict(
        rms_dbfs=measure(ratio_db(rms2), "dBFS"),
        sample_peak_dbfs=measure(ratio_db(peak), "dBFS"),
        crest_db=measure(ratio_db(peak, rms2), "dB"),
        short_crest_db=measure(np.median(crests) if len(crests) else None, "dB"),
        attack_body_db=measure(np.median(hits) if len(hits) >= 3 else None, "dB", "candidate", 0.4),
    ), drop


def echo(x):
    # Independent windows. Avoid giving narrow, periodic pitches a delay label.
    length = min(4 * SR, len(x) // 2)
    if length < SR:
        return None, None, 0
    votes = []
    for pos in range(0, len(x) - length + 1, length):
        a = x[pos : pos + length].mean(axis=1)
        a = a - a.mean()
        if power(a) < 1e-12:
            continue
        y = fft.rfft(a, n=length * 2)
        mag = y.real**2 + y.imag**2
        if mag.max() > 0.02 * mag.sum():
            continue
        ac = fft.irfft(mag, n=length * 2)[: min(int(0.85 * SR), length // 2)]
        ac = ac / ac[0]
        lo = int(0.06 * SR)
        peak = int(np.argmax(ac[lo:])) + lo
        if ac[peak] > 0.085 and ac[peak] - np.median(np.abs(ac[lo:])) > 0.07:
            votes.append((peak, float(ac[peak])))
    if not votes:
        return None, None, 0
    cluster = max(([v for v in votes if abs(v[0] - p) <= SR * 0.002] for p, _ in votes), key=len)
    if len(cluster) < 2:
        return None, None, len(cluster)
    return (
        float(np.median([v[0] for v in cluster])) * 1000 / SR,
        float(np.median([v[1] for v in cluster])),
        len(cluster),
    )


def read_stems(folder, mix, start, end, allow_fold=False):
    summed = np.zeros_like(mix)
    guitar = None
    for name in STEMS:
        track, _ = decode(folder / (name + ".wav"), start, end)
        if allow_fold and mix.shape[1] == 1 and track.shape[1] == 2:
            track = track.mean(axis=1, keepdims=True)
        if track.shape != mix.shape:
            raise ValueError("unaligned stems")
        summed += track
        if name == "guitar":
            guitar = track
    error = power(mix - summed)
    if power(mix) < 1e-14 or power(guitar) < 1e-14 or error > power(mix) * 0.1:
        raise ValueError("reconstruction mismatch or silent stem")
    return guitar, ratio_db(error, power(mix))


def separate(args, mix):
    if args.isolated or args.separation == "off":
        return mix, "not_needed" if args.isolated else "off", None
    backend = (
        [sys.executable, "-m", "demucs.separate"] if importlib.util.find_spec("demucs") else None
    )
    if backend is None and shutil.which("demucs"):
        backend = [shutil.which("demucs")]
    try:
        if args.stems:
            guitar, res = read_stems(args.stems, mix, args.start, args.end)
            return guitar, "supplied", res
        if not backend:
            return mix, "unavailable", None
        repo = args.repo or os.environ.get("TONE_CRAFT_DEMUCS_REPO")
        if repo and not (Path(repo) / "htdemucs_6s.yaml").is_file():
            return mix, "no_local_model", None
        if not repo and args.separation == "auto":
            return mix, "no_local_model", None
        with tempfile.TemporaryDirectory(prefix="tone-") as temp:
            wav = Path(temp) / "clip.wav"
            sp.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "f32le",
                    "-ar",
                    str(SR),
                    "-ac",
                    str(mix.shape[1]),
                    "-i",
                    "pipe:0",
                    "-c:a",
                    "pcm_f32le",
                    str(wav),
                ],
                input=mix.tobytes(),
                check=True,
                stderr=sp.DEVNULL,
            )
            cmd = backend + [
                "-n",
                "htdemucs_6s",
                "--device",
                "cpu",
                "--float32",
                "--clip-mode",
                "rescale",
                "--shifts",
                "0",
                "-o",
                temp,
            ]
            if repo:
                cmd.extend(["--repo", str(Path(repo).resolve())])
            sp.run(
                [*cmd, str(wav)],
                cwd=temp,
                stdout=sp.DEVNULL,
                stderr=sp.DEVNULL,
                check=True,
                timeout=3600,
            )
            guitar, res = read_stems(
                Path(temp) / "htdemucs_6s" / "clip", mix, 0, None, allow_fold=True
            )
            return guitar, "demucs", res
    except (OSError, ValueError, sp.SubprocessError):
        return mix, "rejected" if args.stems else "failed", None


def analyze(args):
    if args.end is not None and args.end <= args.start:
        raise ValueError("end must follow start")
    if args.stems and (args.isolated or args.separation != "auto"):
        raise ValueError("use stems alone with the original mix")
    sha = digest(args.input)
    mix, source_rate = decode(args.input, args.start, args.end)
    if digest(args.input) != sha:
        raise ValueError("input changed during decode")
    selected, status, residual = separate(args, mix)
    source = "isolated" if args.isolated else ("mix" if selected is mix else "guitar_estimate")
    spectrum, drive = spectral(selected)
    dyn, tail = dynamics(selected)
    delay, score, repeats = echo(selected)
    space = dict(
        selected=stereo(selected, "analysis"),
        mix=stereo(mix, "mix_metrics"),
        echo_ms=measure(delay, "ms", "candidate", 0.35),
        echo_score=measure(score, "ratio", "candidate", 0.35),
        repeat_windows=repeats,
        tail_drop20_ms=measure(tail, "ms", "candidate", 0.25),
        reverb_rt60_ms=measure(None, "ms", "candidate"),
        reconstruction_error_db=measure(residual, "dB", "analysis"),
    )

    def evidence(key, kind, method, parents, **more):
        return dict(id=key, kind=kind, method=method, parents=parents, **more)

    identity = dict(
        title=args.title,
        recording=args.recording,
        source_sha256=sha,
        source_rate_hz=source_rate,
        analysis_rate_hz=SR,
        channels=mix.shape[1],
        analysis_source=source,
        separation=status,
        analyzer="tone-craft/1.0",
    )
    data = dict(
        schema_version="1.0",
        identity=identity,
        revisions=dict(
            spec_revision=1,
            build_revision=None,
            built_from_spec_revision=None,
            readback_revision=None,
        ),
        segments=[
            dict(
                id="target",
                role=args.role,
                start_s=round(args.start * SR) / SR,
                end_s=(round(args.start * SR) + len(mix)) / SR,
                tempo=measure(None, "bpm", "candidate"),
                provenance=["source"],
            )
        ],
        evidence=[
            evidence("source", "source", "Local recording", [], source_ref=sha),
            evidence(
                "mix_metrics",
                "measurement",
                "Decoded source, stereo and residual reference",
                ["source"],
            ),
            evidence(
                "analysis",
                "measurement",
                f"{source}, {status}, Hann 4096, hop 2048, 100 ms crest",
                ["mix_metrics"],
            ),
            evidence(
                "candidate",
                "inference",
                "Screened harmonic, transient, lag and tail candidates only",
                ["analysis"],
            ),
            evidence(
                "intent", "choice", "Provisional audition goals, pending listening", ["analysis"]
            ),
        ],
        spectrum={"target": spectrum},
        dynamics={"target": dyn},
        drive={"target": drive},
        space={"target": space},
        scenes=[
            dict(
                id="main",
                segments=["target"],
                intent="Preserve the attack and match the sustained note by ear",
                level_delta_db=measure(0, "dB", "intent", 1),
                first_echo_ms=measure(None, "ms", "intent"),
                return_db=measure(None, "dB", "intent"),
                trails="unknown",
                provenance=["intent"],
            )
        ],
        acceptance=[
            dict(
                segment="target",
                check="Compare the same phrase at matched loudness, then check muted noise and tails",
                priority="must",
                provenance=["intent"],
            )
        ],
    )
    return validate(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--start", type=seconds, default=0.0)
    parser.add_argument("--end", type=seconds)
    parser.add_argument("--title", default="untitled")
    parser.add_argument("--recording", default="unspecified")
    parser.add_argument("--role", default="unclassified")
    parser.add_argument(
        "--isolated", action="store_true", help="input already contains the isolated guitar"
    )
    parser.add_argument(
        "--stems", type=Path, help="aligned full-length six WAV stems, same origin as input"
    )
    parser.add_argument(
        "--repo", type=Path, help="trusted local Demucs model repository for offline separation"
    )
    parser.add_argument(
        "--separation",
        choices=("auto", "off", "demucs"),
        default="auto",
        help="auto uses a local repo only; explicit demucs can fetch weights",
    )
    parser.add_argument("-o", "--output", type=Path, help="create a new JSON, default stdout")
    args = parser.parse_args()
    try:
        spec = analyze(args)
        ident = spec["identity"]
        print(
            "domain:", ident["analysis_source"], "separation:", ident["separation"], file=sys.stderr
        )
        body = json.dumps(spec, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf8") as f:
                f.write(body)
        else:
            sys.stdout.write(body)
    except (OSError, sp.SubprocessError, ValueError) as exc:
        print(
            str(exc) if type(exc) is ValueError else "audio processing or exclusive output failed",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
