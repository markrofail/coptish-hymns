"""The step size on a real recording: the pitch node and note onsets run on the given syllable times (once,
through the pulse unit's chain), then the step is fitted on the whole hymn and on each half, the node is run
on the pulse unit's sections, and all is checked against the sanity bars below. No ground truth is needed."""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from hymnstring.contracts import HymnText, PreparedText, StepInput, SyllableTimes
from hymnstring.contracts.audio import StepSection
from hymnstring.harness import ContractError
from hymnstring.nodes.pulse_unit.real import Chain, _verse_spans, run_chain
from hymnstring.nodes.step_size import config, run
from hymnstring.nodes.step_size.held import held_pitches, intervals, section_cents
from hymnstring.nodes.step_size.step import estimate
from hymnstring.text import TextError, prepare

# The bars, in one place. A recording passes when the step of verses 0-1 and of verses 2-3 agree to within
# MAX_HALVES_RATIO (larger over smaller; a half with too few moves to give a step is "too few" and not
# counted), the whole hymn's median held move is between MEDIAN_MOVE_MIN and MEDIAN_MOVE_MAX steps, and the
# steps of the node's own sections agree to within MAX_NODE_RATIO (a section with no step is not counted).
MAX_HALVES_RATIO = 1.15
MAX_NODE_RATIO = 1.15
MEDIAN_MOVE_MIN = 1.0
MEDIAN_MOVE_MAX = 2.0
HALVES = ((0, 1), (2, 3))  # the verse indices of each half


@dataclass(frozen=True)
class RealStep:
    """Steps in cents, None when there are too few held notes or moves to give one."""

    whole_step: float | None
    half_steps: tuple[float | None, float | None]
    ratio_max_min: float  # 1.0 when fewer than two halves are judged
    median_move_steps: float | None  # median of the held moves of MOVE_MIN_CENTS or more, in steps
    node_sections: tuple[StepSection, ...] = ()  # the node's own sections on the pulse unit's
    node_ratio_max_min: float = 1.0  # among their steps, larger over smaller; 1.0 with fewer than two

    @property
    def passes(self) -> bool:
        return (self.ratio_max_min <= MAX_HALVES_RATIO
                and self.median_move_steps is not None
                and MEDIAN_MOVE_MIN <= self.median_move_steps <= MEDIAN_MOVE_MAX
                and self.node_ratio_max_min <= MAX_NODE_RATIO)


def _span(spans: dict[int, tuple[float, float]], verses: tuple[int, ...]) -> tuple[float, float] | None:
    got = [spans[v] for v in verses if v in spans]
    return (min(a for a, _ in got), max(b for _, b in got)) if got else None


def check(text: PreparedText, chain: Chain, syllable_times: SyllableTimes) -> RealStep:
    syllables = syllable_times.syllables
    if not syllables:
        raise ContractError("step_size.real: no syllable times")
    starts, cents = held_pitches(chain.pitch_track, chain.note_starts)
    first, last = syllables[0].start_s, syllables[-1].end_s

    def fit(a: float, b: float):
        return estimate(intervals(starts, cents, a, b), section_cents(starts, cents, a, b))

    whole = fit(first, last)
    spans = _verse_spans(text, syllable_times)
    halves: list[float | None] = []
    for verses in HALVES:
        span = _span(spans, verses)
        got = None if span is None else fit(*span)
        halves.append(None if got is None else got.step_cents)
    judged = [h for h in halves if h is not None]
    ratio = max(judged) / min(judged) if len(judged) >= 2 else 1.0
    median = None
    if whole is not None:
        d = intervals(starts, cents, first, last)
        median = float(np.median(d[d >= config.MOVE_MIN_CENTS]) / whole.step_cents)
    node = run(StepInput(pitch_track=chain.pitch_track, note_starts=chain.note_starts, pulse_unit=chain.pulse))
    found = [s.step_cents for s in node.sections if s.step_cents is not None]
    return RealStep(whole_step=None if whole is None else whole.step_cents, half_steps=(halves[0], halves[1]),
                    ratio_max_min=ratio, median_move_steps=median, node_sections=node.sections,
                    node_ratio_max_min=max(found) / min(found) if len(found) >= 2 else 1.0)


def _flag(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def _report(result: RealStep) -> None:
    whole = "no step" if result.whole_step is None else f"{result.whole_step:.1f} c"
    print(f"whole hymn: {whole}")
    for (a, b), step in zip(HALVES, result.half_steps):
        label = f"verses {a}-{b}"
        print(f"{label}: too few" if step is None else f"{label}: {step:.1f} c")
    print(f"halves max/min {result.ratio_max_min:.3f} (at most {MAX_HALVES_RATIO:g}): "
          f"{_flag(result.ratio_max_min <= MAX_HALVES_RATIO)}")
    median = result.median_move_steps
    in_range = median is not None and MEDIAN_MOVE_MIN <= median <= MEDIAN_MOVE_MAX
    shown = "none" if median is None else f"{median:.2f}"
    print(f"median held move {shown} steps (in [{MEDIAN_MOVE_MIN:g}, {MEDIAN_MOVE_MAX:g}]): {_flag(in_range)}")
    for s in result.node_sections:
        step = "no step" if s.step_cents is None else f"{s.step_cents:.1f} c, confidence {s.confidence:.3f}"
        print(f"node section {s.start_s:.2f}-{s.end_s:.2f} s: {step}")
    print(f"node sections max/min {result.node_ratio_max_min:.3f} (at most {MAX_NODE_RATIO:g}): "
          f"{_flag(result.node_ratio_max_min <= MAX_NODE_RATIO)}")
    print(f"overall: {_flag(result.passes)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.step_size.real")
    parser.add_argument("--text", required=True, type=Path, help="a HymnText JSON file")
    parser.add_argument("--recording", required=True, type=Path)
    parser.add_argument("--syllable-times", required=True, type=Path, help="a SyllableTimes JSON file")
    args = parser.parse_args(argv)
    try:
        text = prepare(HymnText.model_validate_json(args.text.read_text(encoding="utf-8")))
        times = SyllableTimes.model_validate_json(args.syllable_times.read_text(encoding="utf-8"))
        chain = run_chain(text, args.recording, times)
        result = check(text, chain, times)
    except (OSError, ValueError, ContractError, TextError) as error:  # ValueError covers bad JSON and pydantic errors
        print(f"real: {error}".replace("\n", " "), file=sys.stderr)
        return 2
    _report(result)
    return 0 if result.passes else 1


if __name__ == "__main__":
    raise SystemExit(main())
