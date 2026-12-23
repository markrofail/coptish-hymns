"""The Slice C Done-when check (D11, D14), recomputed from the files: every phrase passes the round-trip check or is
flagged on the review page, and each stand-in correction is traced to the node that caused it. Stand-in, not a
cantor: nothing here is a cantor's approval."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import ReviewRecord, RoundTripReport
from hymnstring.slice_c.chain import flagged_phrases
from hymnstring.slice_c.standin.readings import STAND_IN
from hymnstring.slice_c.standin.trace import (
    BLAME_ORDER,
    TraceError,
    load_run,
    settled_from_json,
    trace_all,
    traces_json,
)

SETTLED, CORRECTIONS, TRACES, REPORT = "settled.json", "corrections.json", "traces.json", "review_report.txt"
MAX_UNREVIEWED = 2


@dataclass(frozen=True)
class DoneReport:
    phrases: int
    passed: int
    flagged: int
    unflagged_failures: tuple[str, ...]
    corrections: int
    traced: int
    problems: tuple[str, ...]

    @property
    def holds(self) -> bool:
        return not self.problems and not self.unflagged_failures

    def report_lines(self) -> list[str]:
        lines = [f"Done-when check (stand-in, not a cantor): {'HOLDS' if self.holds else 'DOES NOT HOLD'}",
                 f"phrases {self.phrases}: passed the round trip {self.passed}, failed and flagged {self.flagged}, "
                 f"failed and not flagged {len(self.unflagged_failures)}",
                 f"stand-in corrections {self.corrections}: traced to a node {self.traced}"]
        lines += [f"problem: {p}" for p in self.problems]
        return lines


def _load(path: Path, problems: list[str], what: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        problems.append(f"{what}: cannot read {path}: {error}")
        return None


def _unwrap(data, key: str, name: str, problems: list[str]):
    """The payload of a labelled review file; a missing or wrong stand-in label is a problem."""
    if data is None:
        return None
    if not isinstance(data, dict) or data.get("label") != STAND_IN or key not in data:
        problems.append(f"{name}: not labelled {STAND_IN!r} with a {key!r} field")
        return data.get(key) if isinstance(data, dict) else None
    return data[key]


def check_done(run: Path, review: Path, starts: Sequence[float | None], interpreter: str = "claude") -> DoneReport:
    run, review = Path(run), Path(review)
    folder = run / interpreter
    problems: list[str] = []

    # 1. every phrase passes the round trip or the page flags it (D14)
    phrases = passed = flagged = 0
    unflagged: list[str] = []
    report = None
    try:
        report = RoundTripReport.model_validate_json((folder / "round_trip_check.out.json").read_text(encoding="utf-8"))
        shown = flagged_phrases((folder / "page.html").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        problems.append(f"clause 1: cannot read the round-trip report or the review page in {folder}: {error}")
        shown = {}
    if report is not None:
        phrases = len(report.phrases)
        for check in report.phrases:
            if check.passed:
                passed += 1
            elif check.phrase_id in shown:
                flagged += 1
            else:
                unflagged.append(check.phrase_id)
                problems.append(f"{check.phrase_id}: fails the round trip but the review page does not flag it")

    # 2. each correction names a node, and the traces agree
    raw_traces = _unwrap(_load(review / TRACES, problems, "traces"), "traces", TRACES, problems)
    raw_traces = raw_traces if isinstance(raw_traces, list) else []
    by_phrase = {t.get("phrase_id"): t for t in raw_traces if isinstance(t, dict)}
    raw_records = _load(review / CORRECTIONS, problems, "corrections")
    records: list[ReviewRecord] = []
    for entry in raw_records if isinstance(raw_records, list) else []:
        try:
            records.append(ReviewRecord.model_validate(entry))
        except ValueError as error:
            problems.append(f"{entry.get('phrase_id') if isinstance(entry, dict) else '?'}: bad correction: {error}")
    traced = 0
    for record in records:
        pid, ok = record.phrase_id, True
        if record.reviewer != STAND_IN:
            problems.append(f"{pid}: the correction's reviewer is {record.reviewer!r}, not the stand-in")
            ok = False
        if record.caused_by not in BLAME_ORDER:
            problems.append(f"{pid}: caused_by is {record.caused_by!r}, not one of the nodes")
            ok = False
        trace = by_phrase.get(pid)
        if trace is None:
            problems.append(f"{pid}: the correction has no trace in {TRACES}")
            ok = False
        elif trace.get("caused_by") != record.caused_by:
            problems.append(f"{pid}: caused_by {record.caused_by!r} differs from its trace's {trace.get('caused_by')!r}")
            ok = False
        traced += ok

    # 3. every cited stage file exists
    for pid, trace in by_phrase.items():
        cited = sorted({c.get("stage_file") for s in trace.get("syllables", []) for c in s.get("checks", [])
                        if isinstance(c, dict)})
        for name in cited:
            if not isinstance(name, str) or not (run / name).is_file():
                problems.append(f"{pid}: the trace cites the stage file {name}, which is not in {run}")

    # 4. the traces recomputed from the files equal traces.json
    settled_raw = _unwrap(_load(review / SETTLED, problems, "settled"), "phrases", SETTLED, problems)
    settled = None
    if isinstance(settled_raw, dict):
        try:
            settled = settled_from_json(settled_raw)
        except (KeyError, TypeError, ValueError) as error:
            problems.append(f"settled: bad {SETTLED}: {error!r}")
    if settled is not None:
        try:
            now = {t["phrase_id"]: t for t in traces_json(trace_all(load_run(run, interpreter), settled, starts))}
        except (TraceError, KeyError, TypeError, ValueError, IndexError) as error:
            problems.append(f"cannot recompute the traces from the files: {error}")
        else:
            for pid in sorted({*now, *by_phrase}, key=lambda x: (len(x), x)):
                if now.get(pid) != by_phrase.get(pid):
                    problems.append(f"{pid}: {TRACES} differs from the trace recomputed from the files")

        # 5. unreviewed phrases are listed as such, and few
        unreviewed = sorted((pid for pid, s in settled.items() if s.decided_by == "unreviewed"),
                            key=lambda x: (len(x), x))
        if len(unreviewed) > MAX_UNREVIEWED:
            problems.append(f"{len(unreviewed)} phrases are unreviewed ({', '.join(unreviewed)}); more than "
                            f"{MAX_UNREVIEWED} is a problem (D12 rule 6)")
        corrected = {r.phrase_id for r in records}
        for pid, s in settled.items():
            if s.accepted is False and pid not in corrected:
                problems.append(f"{pid}: the reference differs from the chain but there is no correction")
        if report is not None:
            for check in report.phrases:
                if check.phrase_id not in settled:
                    problems.append(f"{check.phrase_id}: not listed in {SETTLED} (neither reviewed nor unreviewed)")

    return DoneReport(phrases, passed, flagged, tuple(unflagged), len(records), traced, tuple(problems))
