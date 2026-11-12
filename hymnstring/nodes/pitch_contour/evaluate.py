"""The pitch contour node scored on synthetic hymns.

Seeds 1000 to 1199 are held out: no constant or detector was tuned on them (tuning used 0 to 199).
Seeds 1000 to 1023 also sit inside the test suite. Any change to the detector must therefore report
the full 200-seed run of this CLI (`--first-seed 1000 --count 200`), and must not be tuned until the
in-suite test passes. The CLI exits 1 if a Done-when criterion fails.
"""

import argparse
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from hymnstring.contracts import GroundTruth, PitchTrack, SynthSettings, Voice
from hymnstring.nodes.pitch_contour import run
from hymnstring.nodes.pitch_contour.vibrato import VibratoScore, score_vibrato
from hymnstring.synth import random_hymn, random_settings, synthesise, write_wav


def conditions(seed: int) -> SynthSettings:
    """The random hymn's settings, recorded as the node will hear it: true pitch every 10 ms, 44.1 kHz on
    every fifth seed (so loading resamples), noise of none, 20, 10 or 0 dB by `seed % 4`, and echo on
    every other run of four seeds (`(seed // 4) % 2`), so that each noise level is heard both dry and
    echoed."""
    phrases = len(random_hymn(seed).string.phrases)
    return random_settings(seed, phrases).model_copy(
        update={
            "hop_s": 0.01,
            "sample_rate_hz": 44100 if seed % 5 == 0 else 16000,
            "noise_snr_db": (None, 20.0, 10.0, 0.0)[seed % 4],
            "echo_rt60_s": 1.2 if (seed // 4) % 2 else None,
        }
    )


@dataclass(frozen=True)
class PitchScore:
    frames: int  # frames voiced in both tracks, which the error is taken over
    median_cents: float
    p90_cents: float
    voiced_recall: float  # of truth-voiced frames, the share the node calls voiced
    voiced_false_alarm: float  # of truth-silent frames, the share the node calls voiced


def _arrays(track: PitchTrack, size: int) -> np.ndarray:
    return np.array([np.nan if f is None else f for f in track.f0_hz[:size]], dtype=np.float64)


def score_pitch(truth: PitchTrack, got: PitchTrack) -> PitchScore:
    """Frame i of each track is at i x hop; frames past the shorter track are left out."""
    return _pooled([_tally(truth, got)])


def _tally(truth: PitchTrack, got: PitchTrack) -> tuple[np.ndarray, int, int, int, int]:
    size = min(len(truth.f0_hz), len(got.f0_hz))
    true_f0, got_f0 = _arrays(truth, size), _arrays(got, size)
    true_voiced, got_voiced = ~np.isnan(true_f0), ~np.isnan(got_f0)
    both = true_voiced & got_voiced
    errors = np.abs(1200 * np.log2(got_f0[both] / true_f0[both]))
    return (
        errors,
        int(true_voiced.sum()),
        int((true_voiced & got_voiced).sum()),
        int((~true_voiced).sum()),
        int((~true_voiced & got_voiced).sum()),
    )


def _pooled(parts: list[tuple[np.ndarray, int, int, int, int]]) -> PitchScore:
    errors = np.concatenate([p[0] for p in parts]) if parts else np.empty(0)
    voiced, hit, silent, false = (sum(p[i] for p in parts) for i in (1, 2, 3, 4))
    return PitchScore(
        frames=int(errors.size),
        median_cents=float(np.median(errors)) if errors.size else float("nan"),
        p90_cents=float(np.percentile(errors, 90)) if errors.size else float("nan"),
        voiced_recall=hit / voiced if voiced else 1.0,
        voiced_false_alarm=false / silent if silent else 0.0,
    )


def _pooled_vibrato(scores: list[VibratoScore]) -> VibratoScore:
    return VibratoScore(*(sum(getattr(s, f) for s in scores) for f in
                          ("planted", "measurable", "found", "reported", "false_alarms")))


def _hear(seed: int, folder: Path) -> tuple[GroundTruth, PitchTrack]:
    """Sing the seed's hymn under its conditions and run the node on the recording."""
    sung = synthesise(random_hymn(seed).string, conditions(seed))
    path = folder / f"hymn{seed}.wav"
    write_wav(path, sung.samples, sung.sample_rate_hz)
    voice = Voice(
        path=str(path),
        sample_rate_hz=sung.sample_rate_hz,
        duration_s=len(sung.samples) / sung.sample_rate_hz,
        backend="bypass",
        accompaniment_path=None,
    )
    got = run(voice)
    path.unlink()
    return sung.truth, got


def _collect(seeds: range) -> list[tuple[int, tuple, VibratoScore]]:
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for seed in seeds:
            truth, got = _hear(seed, Path(folder))
            rows.append(
                (
                    seed,
                    _tally(truth.pitch_track, got),
                    score_vibrato(truth.pitch_track.vibrato, got.vibrato),
                )
            )
    return rows


def evaluate(seeds: range) -> tuple[PitchScore, VibratoScore]:
    """Pitch and vibrato scores pooled over the seeds' hymns."""
    rows = _collect(seeds)
    return _pooled([r[1] for r in rows]), _pooled_vibrato([r[2] for r in rows])


def _line(pitch: PitchScore, vibrato: VibratoScore) -> str:
    return (
        f"median {pitch.median_cents:.2f} c, p90 {pitch.p90_cents:.2f} c, "
        f"voiced recall {pitch.voiced_recall:.3f}, false alarm {pitch.voiced_false_alarm:.3f} | "
        f"vibrato {vibrato.found}/{vibrato.measurable} found (recall {vibrato.recall:.3f}), "
        f"{vibrato.false_alarms}/{vibrato.reported} false (rate {vibrato.false_alarm_rate:.3f})"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.pitch_contour.evaluate")
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--count", type=int, default=200)
    args = parser.parse_args(argv)
    seeds = range(args.first_seed, args.first_seed + args.count)
    rows = _collect(seeds)
    pitch = _pooled([r[1] for r in rows])
    vibrato = _pooled_vibrato([r[2] for r in rows])
    print(f"seeds {seeds.start} to {seeds.stop - 1} ({len(rows)} hymns), {pitch.frames} frames voiced in both")
    print(f"overall: {_line(pitch, vibrato)}")
    groups = {
        "sample rate": lambda c: f"{c.sample_rate_hz} Hz",
        "noise": lambda c: "none" if c.noise_snr_db is None else f"{c.noise_snr_db:g} dB",
        "echo": lambda c: "on" if c.echo_rt60_s else "off",
    }
    for title, key in groups.items():
        labels = {}
        for row in rows:
            labels.setdefault(key(conditions(row[0])), []).append(row)
        for label, members in sorted(labels.items()):
            print(f"{title} {label} ({len(members)}): "
                  f"{_line(_pooled([m[1] for m in members]), _pooled_vibrato([m[2] for m in members]))}")
    criteria = [
        ("median pitch error under 20 cents", f"{pitch.median_cents:.2f} cents", pitch.median_cents < 20),
        ("vibrato recall at least 0.9", f"{vibrato.recall:.3f}", vibrato.recall >= 0.9),
        ("vibrato false-alarm rate under 0.05", f"{vibrato.false_alarm_rate:.3f}", vibrato.false_alarm_rate < 0.05),
    ]
    for name, number, ok in criteria:
        print(f"{name}: {number} {'PASS' if ok else 'FAIL'}")
    return 0 if all(ok for *_, ok in criteria) else 1


if __name__ == "__main__":
    raise SystemExit(main())
