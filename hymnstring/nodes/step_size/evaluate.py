"""Scoring for the step size node on longer synthetic hymns with drift: the step found, over the true step.

Tune only on seeds 0 to 199. Seeds 1000 to 1023 also sit inside the test suite (through `--true-inputs`).
Held-out ranges, each run once: 1000 to 1199 and 1400 to 1599 on the first step size, 1200 to 1399 on the
pulse/step redesign with Task 4's settings, and 1600 to 1799 on the redesign with the step's own cuts (Task 5)."""

import argparse
import math
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import HymnString, OnsetsInput, PulseInput, StepInput, StepSize, SynthSettings, Voice
from hymnstring.nodes.note_onsets import run as onsets_run
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pulse_unit import run as pulse_run
from hymnstring.nodes.pulse_unit.evaluate import _weighted_median, synthetic_text
from hymnstring.nodes.pulse_unit.evaluate import test_hymn as pulse_test_hymn
from hymnstring.nodes.step_size import run
from hymnstring.synth import realistic, synthesise, true_values, write_wav

DRIFTS = (0.0, 15.0, -15.0, 30.0, -30.0)  # cents a minute
TOLERANCE = 0.10
TARGET = 0.95


def test_settings(seed: int) -> tuple[HymnString, SynthSettings]:
    """The pulse unit's test hymn with a drift chosen by the seed."""
    string, settings = pulse_test_hymn(seed)
    return string, settings.model_copy(update={"drift_cents_per_min": DRIFTS[(seed // 16) % 5]})


def score(truth: StepSize, got: StepSize) -> list[float]:
    """For each true section, the time-weighted median of the steps found over its span, over its step.
    NaN when none was found there, and NaN counts as a miss."""
    ratios = []
    for t in truth.sections:
        pairs = []
        for g in got.sections:
            overlap = min(t.end_s, g.end_s) - max(t.start_s, g.start_s)
            if overlap > 0 and g.step_cents is not None:
                pairs.append((g.step_cents, overlap))
        ratios.append(_weighted_median(pairs) / t.step_cents if pairs else math.nan)
    return ratios


def hear(seed: int, folder: Path, true_inputs: bool = False, true_pulse: bool = False,
         realism: bool = False) -> list[float]:
    """Sing the seed's test hymn, run the chain and score the step by true section. With `true_inputs`,
    no audio or model: the true pitch track, note starts and pulse unit go to the node. With
    `true_pulse`, the whole chain runs but the node gets the true pulse unit. With `realism`, the settings
(drift kept) pass through `realistic`, so the hymn is sung with scatter, uneven levels and tempo drift."""
    return _hear(seed, folder, true_inputs, true_pulse, realism)[0]


def _hear(seed: int, folder: Path, true_inputs: bool, true_pulse: bool,
          realism: bool = False) -> tuple[list[float], StepSize, StepSize]:
    """The ratios, the true step size and the node's."""
    string, settings = test_settings(seed)
    if realism:
        settings = realistic(settings, seed)
    if true_inputs:
        truth = true_values(string, settings)
        track, notes, pulse = truth.pitch_track, truth.note_starts, truth.pulse_unit
    else:
        sung = synthesise(string, settings)
        truth = sung.truth
        path = folder / f"hymn{seed}.wav"
        write_wav(path, sung.samples, sung.sample_rate_hz)
        voice = Voice(path=str(path), sample_rate_hz=sung.sample_rate_hz,
                      duration_s=len(sung.samples) / sung.sample_rate_hz, backend="bypass",
                      accompaniment_path=None)
        try:
            track = pitch_run(voice)
            notes = onsets_run(OnsetsInput(voice=voice, pitch_track=track, syllable_times=truth.syllable_times))
        finally:
            path.unlink(missing_ok=True)
        pulse = truth.pulse_unit if true_pulse else pulse_run(PulseInput(
            voice=voice, text=synthetic_text(string, settings),
            syllable_times=truth.syllable_times, note_starts=notes))
    got = run(StepInput(pitch_track=track, note_starts=notes, pulse_unit=pulse))
    return score(truth.step_size, got), truth.step_size, got


@dataclass(frozen=True)
class Summary:
    """Shares of true sections whose found step is within 10% (w10) or 20% (w20) of the true one, that got no
    step (none), or are a factor of two off: within 10% of twice or half of it (factor_two)."""

    w10: float
    w20: float
    none: float
    factor_two: float


def summary(ratios: list[float]) -> Summary:
    n = len(ratios)
    if n == 0:
        return Summary(0.0, 0.0, 0.0, 0.0)
    return Summary(
        w10=sum(abs(r - 1) <= 0.10 for r in ratios) / n,
        w20=sum(abs(r - 1) <= 0.20 for r in ratios) / n,
        none=sum(math.isnan(r) for r in ratios) / n,
        factor_two=sum(abs(r / 2 - 1) <= 0.10 or abs(2 * r - 1) <= 0.10 for r in ratios) / n,
    )


def realism_bars(stats: Summary) -> list[tuple[str, bool]]:
    """The realism bars of PLAN.md item 6, each with whether it holds."""
    return [
        (f"within 10% {stats.w10:.3f} >= 0.65", stats.w10 >= 0.65),
        (f"within 20% {stats.w20:.3f} >= 0.85", stats.w20 >= 0.85),
        (f"none {stats.none:.3f} <= 0.02", stats.none <= 0.02),
        (f"factor 2 {stats.factor_two:.3f} <= 0.02", stats.factor_two <= 0.02),
    ]


def _hit(ratio: float) -> bool:
    return abs(ratio - 1) <= TOLERANCE


def _share(ratios: list[float]) -> str:
    good = sum(map(_hit, ratios))
    return f"{good}/{len(ratios)} = {good / len(ratios):.3f}"


def _main(args: argparse.Namespace) -> int:
    if args.count < 1:
        print(f"evaluate: --count must be at least 1, not {args.count}", file=sys.stderr)
        return 2
    seeds = range(args.first_seed, args.first_seed + args.count)
    ratios: dict[int, list[float]] = {}
    good_s = total_s = 0.0  # seconds of true sections whose step is within 10%, and all of them
    found = true = 0
    with tempfile.TemporaryDirectory() as folder:
        for seed in seeds:
            ratios[seed], truth, got = _hear(seed, Path(folder), args.true_inputs, args.true_pulse, args.realism)
            for ratio, section in zip(ratios[seed], truth.sections):
                total_s += section.end_s - section.start_s
                good_s += (section.end_s - section.start_s) * _hit(ratio)
            found, true = found + len(got.sections), true + len(truth.sections)
    every = [r for rs in ratios.values() for r in rs]
    print(f"seeds {seeds.start} to {seeds.stop - 1} ({len(ratios)} hymns, {len(every)} sections)")
    print(f"overall: within 10% in {_share(every)}")
    stats = summary(every)
    print(f"summary: w10 {stats.w10:.3f} w20 {stats.w20:.3f} none {stats.none:.3f} factor2 {stats.factor_two:.3f}")
    groups = {
        "noise": lambda s: "none" if test_settings(s)[1].noise_snr_db is None else f"{test_settings(s)[1].noise_snr_db:g} dB",
        "echo": lambda s: "on" if test_settings(s)[1].echo_rt60_s else "off",
        "drift": lambda s: f"{test_settings(s)[1].drift_cents_per_min:g}",
    }
    if not args.realism:  # realistic() sets timing_wobble to 0, so the group only means something in plain mode
        groups["wobble"] = lambda s: f"{test_settings(s)[1].timing_wobble:g}"
    for title, key in groups.items():
        labels: dict[str, list[float]] = {}
        for seed, rs in ratios.items():
            labels.setdefault(key(seed), []).extend(rs)
        for label, rs in sorted(labels.items()):
            print(f"{title} {label} ({len(rs)}): within 10% in {_share(rs)}")
    misses = [f"{seed}:{r:.3f}" for seed, rs in ratios.items() for r in rs if not _hit(r)]
    print("misses (seed:ratio): " + (", ".join(misses) if misses else "none"))
    print(f"time-weighted: step within 10% over {good_s / total_s:.3f} of true-section time")
    print(f"sections found: {found} against {true} true")
    if args.realism:
        bars = realism_bars(stats)
        for label, held in bars:
            print(f"realism bar {label}: {'PASS' if held else 'FAIL'}")
        ok = all(held for _, held in bars)
        print(f"realism bars: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    share = sum(map(_hit, every)) / len(every)
    ok = share >= TARGET
    print(f"step within 10% in at least 95% of sections: {share:.3f} {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.step_size.evaluate")
    parser.add_argument("--first-seed", type=int, default=1000)
    parser.add_argument("--count", type=int, default=200)
    truth = parser.add_mutually_exclusive_group()
    truth.add_argument("--true-inputs", action="store_true", help="use the true pitch track, notes and pulse unit, no audio")
    truth.add_argument("--true-pulse", action="store_true", help="run the chain but give the node the true pulse unit")
    parser.add_argument("--realism", action="store_true", help="sing with pitch scatter, uneven levels, "
                        "log-normal timing and tempo drift (the drift of the test hymn is kept)")
    return _main(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
