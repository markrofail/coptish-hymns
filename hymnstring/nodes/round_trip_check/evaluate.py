"""Scoring for the round-trip check on synthetic hymns: correct strings must pass, planted faults must fail.

Each seed's hymn is the step node's test hymn (`step_size.evaluate.test_settings`). The pitch track always comes from
the singing (through the pitch node); the step, pulse unit and syllable times come from the synthesiser's own true
values (`--inputs true`) or, for the step and pulse unit, from the pulse and step nodes (`--inputs node`, the syllable
times stay true). With `--realism` the hymn is sung with scatter, uneven levels and tempo drift: that run reports an
operating point and is not judged. The audio chain is slow, so each seed's node outputs are cached as JSON under
`work/rt-eval-cache/` (delete it when a node changes); the check itself runs fresh every time.

Tune only on the dev seeds 0 to 599: choose on 0 to 299 and confirm on 300 to 599. Seeds 1000 to 1799 belong to the
pulse and step evaluations and are never run. Seeds 1800 to 1999 and 2000 to 2199 were this check's first two held-out
ranges (spent: they serve as regression cases only); 2200 to 2399 are the held-out range, run once with the final code.
`--first-seed` has no default so that no range is run by accident.
"""

import argparse
import json
import multiprocessing
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from hymnstring.contracts import OnsetsInput, PitchTrack, PulseInput, PulseUnit, RoundTripInput, RoundTripReport
from hymnstring.contracts import StepInput, StepSize, Voice
from hymnstring.nodes.note_onsets import run as onsets_run
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pulse_unit import run as pulse_run
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.nodes.round_trip_check import config, run
from hymnstring.nodes.round_trip_check.compare import draw_and_judge, motif_pairs
from hymnstring.nodes.round_trip_check.faults import KINDS, PITCH_KINDS, TEXT_KINDS, plant, size_half_notes, to_string
from hymnstring.nodes.step_size import run as step_run
from hymnstring.nodes.step_size.evaluate import test_settings
from hymnstring.notation import parse_hymn, walk_chains
from hymnstring.synth import realistic, synthesise, true_values, write_wav

FAULTS_PER_KIND = 5
BINS = ((0.0, 2.0, "<2"), (2.0, 4.0, "2-4"), (4.0, 10.0, "4-10"), (10.0, float("inf"), ">=10"))
SIZED_KINDS = tuple(k for k in PITCH_KINDS if not k.startswith("motif"))  # a motif fault moves a chain by a constant
BIG_HALF_NOTES = config.RESOLUTION_HALF_NOTES  # the bar is the resolution the report claims
SPENT = range(1000, 2200)  # every seed from 1000 to 2199 has been used by an evaluation
SANITY = (("step x1.25", "step", 1.25), ("step x0.8", "step", 0.8), ("pulse x2", "pulse", 2.0), ("pulse x0.5", "pulse", 0.5))
BAR_CATCH, BAR_BIG, BAR_MOTIF, BAR_SANITY = 0.95, 0.99, 0.99, 0.99
BAR_CORRECT_PERCENT = 1  # at most this many correct hymns in a hundred may fail (with node inputs: fail with true
# inputs as well), rounded down: 2 of 200, 3 of 300 (the owner's tolerance bars, 2026-12-22)
DEFAULT_CACHE = Path(__file__).resolve().parents[3] / "work" / "rt-eval-cache"


@dataclass(frozen=True)
class HymnRow:
    """One correct hymn: the phrases that fail, whether it passes with the true step and pulse, whether a failing
    phrase carries a step-suspect caveat, and which wrong inputs were flagged."""

    seed: int
    failing: tuple[str, ...]
    passes_with_true: bool | None  # None when it passes (or the inputs are true already)
    suspect_caveat: bool
    flagged: dict = field(default_factory=dict)  # sanity label -> flagged
    failing_with_caveat: int = 0  # how many of the failing phrases carry any caveat
    unconfirmed: bool = False  # a phrase carries the "step not confirmed" caveat
    step_given_flagged: bool = False  # the given, unscaled step already carries a step-suspect caveat
    pulse_given_flagged: bool = False  # the given, unscaled pulse already has the pulse unit suspect note
    crash: str = ""  # the seed's evaluation raised: what it said (the hymn then counts as failing)


@dataclass(frozen=True)
class FaultRow:
    seed: int
    kind: str
    size: float | None  # half notes of line moved; None for a text fault
    caught: bool  # a phrase fails that did not fail in the correct string (for a text fault: the faulted phrase has a
    # `text:` error)
    motif_eligible: bool  # a motif fault with another use of the label in the same merged step section (true step)
    motif_caught: bool  # ... and a new `motif:` error
    phrase: str = ""  # id of the first phrase the fault touches
    site_fails: bool = False  # that phrase already fails in the correct string with the same inputs


@dataclass(frozen=True)
class Summary:
    inputs: str  # "true" or "node"
    realism: bool
    hymns: tuple[HymnRow, ...]
    faults: tuple[FaultRow, ...]


def _share(caught: int, total: int) -> float:
    return caught / total if total else 1.0


# ---------------------------------------------------------------- one seed

@dataclass(frozen=True)
class Heard:
    """What the audio chain measured: the pitch track, and the pulse unit and step the nodes found."""

    track: PitchTrack
    pulse: PulseUnit
    step: StepSize


def hear(seed: int, realism: bool, cache: Path) -> Heard:
    """Sings the seed's hymn and runs the pitch, onset, pulse and step nodes on it, or reads the result from the cache."""
    path = cache / ("realism" if realism else "plain") / f"{seed}.json"
    if path.exists():
        parts = json.loads(path.read_text())
        return Heard(PitchTrack.model_validate(parts["track"]), PulseUnit.model_validate(parts["pulse"]),
                     StepSize.model_validate(parts["step"]))
    string, settings = test_settings(seed)
    if realism:
        settings = realistic(settings, seed)
    sung = synthesise(string, settings)
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / f"hymn{seed}.wav"
        write_wav(wav, sung.samples, sung.sample_rate_hz)
        voice = Voice(path=str(wav), sample_rate_hz=sung.sample_rate_hz, duration_s=len(sung.samples) / sung.sample_rate_hz,
                      backend="bypass", accompaniment_path=None)
        track = pitch_run(voice)
        notes = onsets_run(OnsetsInput(voice=voice, pitch_track=track, syllable_times=sung.truth.syllable_times))
    pulse = pulse_run(PulseInput(voice=voice, text=synthetic_text(string, settings),
                                 syllable_times=sung.truth.syllable_times, note_starts=notes))
    step = step_run(StepInput(pitch_track=track, note_starts=notes, pulse_unit=pulse))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"track": track.model_dump(mode="json"), "pulse": pulse.model_dump(mode="json"),
                                                   "step": step.model_dump(mode="json")}))
    temporary.rename(path)
    return Heard(track, pulse, step)


def _scaled(inputs: dict, which: str, factor: float) -> dict:
    """The step or pulse inputs with every value multiplied by `factor` (a deliberately wrong input)."""
    if which == "step":
        step = StepSize(sections=tuple(s.model_copy(update={"step_cents": None if s.step_cents is None else s.step_cents * factor})
                                       for s in inputs["step_size"].sections))
        return inputs | {"step_size": step}
    pulse = PulseUnit(source=inputs["pulse_unit"].source, sections=tuple(
        s.model_copy(update={"half_note_s": s.half_note_s * factor}) for s in inputs["pulse_unit"].sections))
    return inputs | {"pulse_unit": pulse}


def _failing(report: RoundTripReport) -> set[int]:
    return {i for i, phrase in enumerate(report.phrases) if not phrase.passed}


def _with_error(report: RoundTripReport, prefix: str) -> set[int]:
    return {i for i, phrase in enumerate(report.phrases) if any(e.startswith(prefix) for e in phrase.errors)}


def evaluate_seed(seed: int, realism: bool, inputs: str, cache: Path) -> tuple[HymnRow, list[FaultRow]]:
    """The correct hymn and its planted faults checked once, against the chosen inputs."""
    string, settings = test_settings(seed)
    if realism:
        settings = realistic(settings, seed)
    text, truth, heard = synthetic_text(string, settings), true_values(string, settings), hear(seed, realism, cache)
    true_in = dict(pitch_track=heard.track, pulse_unit=truth.pulse_unit, step_size=truth.step_size)
    node_in = dict(pitch_track=heard.track, pulse_unit=heard.pulse, step_size=heard.step)
    chosen = node_in if inputs == "node" else true_in

    def check(s, given):
        return run(RoundTripInput(string=s, text=text, syllable_times=truth.syllable_times, **given))

    hymn = parse_hymn(string.text)
    base = check(string, chosen)
    failing = _failing(base)
    base_motif = _with_error(base, "motif:")
    passes_true = None
    if failing and inputs == "node":
        passes_true = not _failing(check(string, true_in))
    flagged = {}
    for label, which, factor in SANITY:
        wrong = check(string, _scaled(chosen, which, factor))
        flagged[label] = (any(c.startswith("step suspect") for p in wrong.phrases for c in p.caveats) if which == "step"
                          else any(n.startswith("pulse unit suspect") for n in wrong.notes))
    row = HymnRow(seed, tuple(base.phrases[i].phrase_id for i in sorted(failing)), passes_true,
                  any(c.startswith("step suspect") for i in failing for c in base.phrases[i].caveats), flagged,
                  sum(bool(base.phrases[i].caveats) for i in failing),
                  any(c.startswith("step not confirmed") for p in base.phrases for c in p.caveats),
                  step_given_flagged=any(c.startswith("step suspect") for p in base.phrases for c in p.caveats),
                  pulse_given_flagged=any(n.startswith("pulse unit suspect") for n in base.notes))

    chain_of = {w.index: w.chain for w in walk_chains(hymn)}
    pairs = motif_pairs(draw_and_judge(hymn, heard.track, truth.syllable_times, truth.pulse_unit, truth.step_size)[0])
    faults = []
    for kind in KINDS:
        for planted in plant(hymn, kind, seed, FAULTS_PER_KIND):
            report = check(to_string(planted.hymn), chosen)
            if kind in TEXT_KINDS:
                faults.append(FaultRow(seed, kind, None, planted.site in _with_error(report, "text:"), False, False,
                                       hymn.phrases[planted.site].phrase_id, planted.site in failing))
                continue
            size = 0.0 if kind.startswith("motif") else size_half_notes(
                hymn, planted.hymn, truth.syllable_times, truth.pulse_unit, truth.step_size)
            new = _failing(report) - failing
            eligible = kind.startswith("motif") and any(
                pair.same_section and pair.label == planted.info["label"]
                and planted.info["chain"] in (chain_of[pair.phrases[0]], chain_of[pair.phrases[1]]) for pair in pairs)
            motif_caught = bool(_with_error(report, "motif:") - base_motif)
            faults.append(FaultRow(seed, kind, size, bool(new), eligible, motif_caught,
                                   hymn.phrases[planted.site].phrase_id, planted.site in failing))
    return row, faults


# ---------------------------------------------------------------- the figures

def _bin_of(size: float) -> str:
    return next(label for lo, hi, label in BINS if lo <= size < hi)


def bars(summary: Summary) -> list[tuple[str, bool]]:
    """The Done-when bars of PLAN.md Phase 3 item 1, each with whether it holds. Empty for realism, which reports an
    operating point and is not judged. With node inputs the three fault-catch bars are judged over the hymns whose
    correct string passes with those inputs, since a phrase that already fails (a node error) can hide a fault; the
    share over all hymns is printed beside it. Likewise each wrong-input bar is judged over the hymns whose given,
    unscaled step (or pulse) the check does not already flag. The correct-hymn bar allows BAR_CORRECT_PERCENT of the
    hymns, rounded down, to fail; with node inputs it counts only the failing hymns that also fail with true inputs
    (untraced), since the others trace to a node error."""
    if summary.realism:
        return []
    out = []
    failing = [h for h in summary.hymns if h.failing]
    allowed = BAR_CORRECT_PERCENT * len(summary.hymns) // 100
    bar = f"at most {BAR_CORRECT_PERCENT}% of hymns: {allowed}, and no crashes"
    no_crash = not any(h.crash for h in summary.hymns)  # a crash is a code fault, never within the allowance
    if summary.inputs == "true":
        out.append((f"correct hymns failing {len(failing)}/{len(summary.hymns)} ({bar})", len(failing) <= allowed and no_crash))
    else:
        untraced = [h for h in failing if not h.passes_with_true]
        out.append((f"correct hymns failing {len(failing)}/{len(summary.hymns)}, traced to a node error (pass with true "
                    f"inputs) {len(failing) - len(untraced)}/{len(failing)}, untraced {len(untraced)} ({bar})",
                    len(untraced) <= allowed and no_crash))
    passing = {h.seed for h in summary.hymns if not h.failing}

    def catch(name: str, rows: list[FaultRow], caught, bar: str, holds) -> tuple[str, bool]:
        judged = rows if summary.inputs == "true" else [f for f in rows if f.seed in passing]
        hit = sum(caught(f) for f in judged)
        label = f"{name} caught {hit}/{len(judged)}"
        if summary.inputs == "node":
            label += (f" over the {len(passing)} hymns whose correct string passes ({bar}); over all hymns "
                      f"{sum(caught(f) for f in rows)}/{len(rows)}")
        else:
            label += f" ({bar})"
        return label, bool(judged) and holds(hit, len(judged))  # nothing judged is not a pass

    sized = [f for f in summary.faults if f.kind in SIZED_KINDS and f.size is not None]
    out.append(catch("faults of 2 half notes or more", [f for f in sized if f.size >= 2], lambda f: f.caught,
                     f">= {BAR_CATCH:.0%}", lambda hit, n: _share(hit, n) >= BAR_CATCH))
    out.append(catch(f"faults of {BIG_HALF_NOTES} half notes or more", [f for f in sized if f.size >= BIG_HALF_NOTES],
                     lambda f: f.caught, f">= {BAR_BIG:.0%}", lambda hit, n: _share(hit, n) >= BAR_BIG))
    out.append(catch("same-section motif faults", [f for f in summary.faults if f.motif_eligible],
                     lambda f: f.motif_caught, f">= {BAR_MOTIF:.0%}", lambda hit, n: _share(hit, n) >= BAR_MOTIF))
    text = [f for f in summary.faults if f.kind in TEXT_KINDS]
    out.append((f"text faults caught {sum(f.caught for f in text)}/{len(text)} (all)", all(f.caught for f in text)))
    for label, which, _ in SANITY:
        if summary.inputs == "true":
            n = sum(h.flagged.get(label, False) for h in summary.hymns)
            out.append((f"{label} flagged in {n}/{len(summary.hymns)} hymns (>= {BAR_SANITY:.0%})",
                        bool(summary.hymns) and _share(n, len(summary.hymns)) >= BAR_SANITY))
            continue
        # a given input the check already flags tests nothing when scaled: judge only the hymns where it is not
        clean = [h for h in summary.hymns if not (h.step_given_flagged if which == "step" else h.pulse_given_flagged)]
        n = sum(h.flagged.get(label, False) for h in clean)
        every = sum(h.flagged.get(label, False) for h in summary.hymns)
        out.append((f"{label} flagged in {n}/{len(clean)} hymns whose given {which} is not already flagged "
                    f"(>= {BAR_SANITY:.0%}); over all hymns {every}/{len(summary.hymns)}",
                    bool(clean) and _share(n, len(clean)) >= BAR_SANITY))  # nothing judged is not a pass
    return out


def masking_lines(summary: Summary) -> list[str]:
    """A fault is caught only through a phrase that passes in the correct string, so a phrase that already fails there
    (with node inputs, a node error) can hide one. For each kind of bar: how many faults were missed and how many of
    those sit in a hymn whose correct string fails, and the share caught over the hymns whose correct string passes.
    Then each missed fault of BIG_HALF_NOTES or more, and each missed same-section motif fault. With node inputs the
    fault-catch bars use the second share; with true inputs, the first."""
    passing = {h.seed for h in summary.hymns if not h.failing}
    sized = [f for f in summary.faults if f.kind in SIZED_KINDS and f.size is not None and f.size > 0]
    motif = [f for f in summary.faults if f.motif_eligible]
    lines = ["masking (a phrase that already fails in the correct string can hide a fault):"]
    for name, rows, caught in (("faults >=2", [f for f in sized if f.size >= 2], lambda f: f.caught),
                               (f"faults >={BIG_HALF_NOTES}", [f for f in sized if f.size >= BIG_HALF_NOTES],
                                lambda f: f.caught),
                               ("same-section motif", motif, lambda f: f.motif_caught)):
        missed = [f for f in rows if not caught(f)]
        clean = [f for f in rows if f.seed in passing]
        hit = sum(caught(f) for f in clean)
        lines.append(f"  {name}: missed {len(missed)}, {sum(f.seed not in passing for f in missed)} of them in a hymn "
                     f"whose correct string fails; over the {len(passing)} hymns whose correct string passes caught "
                     f"{hit}/{len(clean)} ({_share(hit, len(clean)):.1%})")
    if summary.inputs == "node":
        lines += phrase_level_lines(summary, passing, [("faults >=2", [f for f in sized if f.size >= 2], lambda f: f.caught),
                                                       (f"faults >={BIG_HALF_NOTES}", [f for f in sized if f.size >= BIG_HALF_NOTES], lambda f: f.caught),
                                                       ("same-section motif", motif, lambda f: f.motif_caught)])
    for f in summary.faults:
        big = f.kind in SIZED_KINDS and f.size is not None and f.size >= BIG_HALF_NOTES and not f.caught
        if big or (f.motif_eligible and not f.motif_caught):
            size = f" size {f.size:.1f}" if big else ""
            lines.append(f"  missed: seed {f.seed} {f.kind}{size} at {f.phrase}; correct string "
                         f"{'passes' if f.seed in passing else 'fails'} with these inputs")
    return lines


def phrase_level_lines(summary: Summary, passing: set[int], bars_: list) -> list[str]:
    """Information only: beside each node-input bar (judged over the hymns whose correct string passes), how many hymns
    and faults it judges, and how much a phrase-level mask would exclude instead: a fault is excluded only when its
    own phrase already fails in the correct string."""
    lines = []
    for name, rows, caught in bars_:
        judged = [f for f in rows if f.seed in passing]
        at_phrase = [f for f in rows if not f.site_fails]
        lines.append(f"  {name}: judged over {len(passing)} hymns, {len(judged)} faults; masked at hymn level "
                     f"{len(rows) - len(judged)}/{len(rows)}, at phrase level instead {len(rows) - len(at_phrase)}/{len(rows)}; "
                     f"caught {sum(caught(f) for f in at_phrase)}/{len(at_phrase)} at phrase level")
    return lines


def report_lines(summary: Summary) -> list[str]:
    """The figures, then a verdict line per bar and an overall one."""
    hymns, faults = summary.hymns, summary.faults
    seeds = sorted(h.seed for h in hymns)
    lines = [f"seeds {seeds[0]} to {seeds[-1]} ({len(hymns)} hymns), {'realism' if summary.realism else 'plain'}, "
             f"{summary.inputs} inputs, {len(faults)} planted faults"]
    failing = [h for h in hymns if h.failing]
    lines.append(f"correct hymns failing: {len(failing)}/{len(hymns)}")
    for h in hymns:
        if h.crash:
            lines.append(f"  CRASH {h.crash}")
    lines.append(f"hymns with a step not confirmed (section could not be refitted): "
                 f"{sum(h.unconfirmed for h in hymns)}/{len(hymns)}")
    if summary.inputs == "node":
        node_error = [h for h in failing if h.passes_with_true]
        lines.append(f"failing phrases of node-error hymns carrying any caveat: "
                     f"{sum(h.failing_with_caveat for h in node_error)}/{sum(len(h.failing) for h in node_error)}")
    for h in failing:
        traced = ("" if h.passes_with_true is None else
                  f"; with true inputs: {'passes (node error)' if h.passes_with_true else 'still fails'}")
        lines.append(f"  seed {h.seed}: {', '.join(h.failing)}{traced}; step-suspect caveat on a failing phrase: "
                     f"{'yes' if h.suspect_caveat else 'no'}")
    lines.append("catch share per kind (faults that move the line; size 0 = the line is the same, not scored):")
    for kind in KINDS:
        mine = [f for f in faults if f.kind == kind]
        moving = [f for f in mine if f.size > 0] if kind in SIZED_KINDS else mine
        note = f"   (size 0: {len(mine) - len(moving)})" if kind in SIZED_KINDS else ""
        lines.append(f"  {kind:13s} {sum(f.caught for f in moving)}/{len(moving)}{note}")
    lines.append("catch share per size, half notes of line moved (step, drop, merge, swap):")
    sized = [f for f in faults if f.kind in SIZED_KINDS and f.size is not None and f.size > 0]
    for _, _, label in BINS:
        mine = [f for f in sized if _bin_of(f.size) == label]
        lines.append(f"  {label:5s} {sum(f.caught for f in mine)}/{len(mine)}")
    big = [f for f in sized if f.size >= BIG_HALF_NOTES]
    lines.append(f"  >={BIG_HALF_NOTES} {sum(f.caught for f in big)}/{len(big)}")
    missed = sorted((f.size for f in sized if not f.caught), reverse=True)[:6]
    lines.append(f"  largest missed sizes: {[round(m, 2) for m in missed]}")
    motif = [f for f in faults if f.motif_eligible]
    lines.append(f"motif faults with another use in the same merged step section: caught {sum(f.motif_caught for f in motif)}/{len(motif)}")
    text = [f for f in faults if f.kind in TEXT_KINDS]
    lines.append(f"text faults caught: {sum(f.caught for f in text)}/{len(text)}")
    lines += masking_lines(summary)
    lines.append(f"given input already flagged: step {sum(h.step_given_flagged for h in hymns)}/{len(hymns)}, "
                 f"pulse {sum(h.pulse_given_flagged for h in hymns)}/{len(hymns)}")
    lines.append("wrong inputs flagged: " + ", ".join(
        f"{label} {sum(h.flagged.get(label, False) for h in hymns)}/{len(hymns)}" for label, _, _ in SANITY))
    held = bars(summary)
    for label, ok in held:
        lines.append(f"bar {label}: {'PASS' if ok else 'FAIL'}")
    if held:
        lines.append(f"Done-when bars: {'PASS' if all(ok for _, ok in held) else 'FAIL'}")
    else:
        lines.append("realism: operating point reported, not judged")
    return lines


# ---------------------------------------------------------------- running

def _work(args):
    """One seed; a crash is a failing hymn that names the seed, so that one bad seed does not end the run."""
    try:
        return evaluate_seed(*args)
    except Exception as error:  # noqa: BLE001 - recorded and counted against the bars
        return HymnRow(args[0], ("crash",), None, False, {}, crash=f"seed {args[0]}: {type(error).__name__}: {error}"), []


def _initialise(overrides: dict) -> None:
    for name, value in overrides.items():
        setattr(config, name, value)


def evaluate(seeds: range, realism: bool, inputs: str, jobs: int, cache: Path, overrides: dict) -> Summary:
    tasks = [(seed, realism, inputs, cache) for seed in seeds]
    if jobs <= 1:
        _initialise(overrides)
        done = [_work(task) for task in tasks]
    else:
        with multiprocessing.get_context("spawn").Pool(jobs, _initialise, (overrides,)) as pool:
            done = []
            for k, result in enumerate(pool.imap_unordered(_work, tasks), 1):
                done.append(result)
                if k % 10 == 0:
                    print(f"  {k}/{len(tasks)} seeds", file=sys.stderr, flush=True)
    done.sort(key=lambda result: result[0].seed)
    return Summary(inputs, realism, tuple(row for row, _ in done), tuple(f for _, rows in done for f in rows))


def _setting(text: str) -> tuple[str, float]:
    name, _, value = text.partition("=")
    if not hasattr(config, name) or not value:
        raise argparse.ArgumentTypeError(f"--set takes NAME=VALUE with NAME a setting in config, not {text!r}")
    return name, float(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.round_trip_check.evaluate")
    parser.add_argument("--first-seed", type=int, required=True)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--inputs", choices=("true", "node"), default="true")
    parser.add_argument("--realism", action="store_true", help="sing with scatter, uneven levels and tempo drift; not judged")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--set", dest="overrides", action="append", type=_setting, default=[], metavar="NAME=VALUE",
                        help="try a config setting for this run only")
    args = parser.parse_args(argv)
    if args.count < 1:
        print(f"evaluate: --count must be at least 1, not {args.count}", file=sys.stderr)
        return 2
    wanted = range(args.first_seed, args.first_seed + args.count)
    if wanted.start < SPENT.stop and wanted.stop > SPENT.start:
        print(f"evaluate: seeds {wanted.start} to {wanted.stop - 1} overlap {SPENT.start} to {SPENT.stop - 1}, "
              f"which are spent by earlier evaluations; tune on 0 to 599 and run 2200 to 2399 once", file=sys.stderr)
        return 2
    summary = evaluate(range(args.first_seed, args.first_seed + args.count), args.realism, args.inputs, args.jobs,
                       args.cache_dir, dict(args.overrides))
    print("\n".join(report_lines(summary)))
    return 0 if all(ok for _, ok in bars(summary)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
