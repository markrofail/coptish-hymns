"""Slice C stand-in tracing (D11) and the Done-when check: stand-in, not a cantor."""

import dataclasses
import json
import shutil
from pathlib import Path

import pytest

from hymnstring.contracts import HymnString, NoteStarts, PitchTrack, PulseUnit, StepSize, SyllableTimes
from hymnstring.slice_c import command
from hymnstring.slice_c.standin import __main__ as standin_cli
from hymnstring.slice_c.standin.done import check_done
from hymnstring.slice_c.standin.readings import STAND_IN, Event, PhraseReading, events_to_notation
from hymnstring.slice_c.standin.settle import Settled
from hymnstring.slice_c.standin.trace import (
    BLAME_ORDER,
    RunFiles,
    Trace,
    trace_all,
    trace_phrase,
    with_causes,
)
from hymnstring.synth import true_values
from tests.slice_c_helpers import SETTINGS, cli, make_case, read_json
from tests.test_slice_c_readings import SOUNDS, TEXT

P1 = [(0, 0, 2), (1, 1, 2), (2, 2, 2), (3, 3, 2), (4, 4, 2)]
GAP = 0.6


def reading(spec, *, half=0.3, step=150.0, t0=1.0, pid="p1") -> PhraseReading:
    events = tuple(Event(round(t0 + GAP * i, 3), "note", s, level, length, False, None)
                   for i, (s, level, length) in enumerate(spec))
    return PhraseReading(pid, events, {}, half, step, True, "")


def chain_of(spec) -> HymnString:
    notation = events_to_notation(reading(spec), TEXT, SOUNDS)
    return HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": notation}]})


def make_run(tmp_path, chain_spec, ref_spec=P1, *, onsets=None) -> tuple[RunFiles, PhraseReading, list[float]]:
    """A run of one phrase of 5 syllables: every node agrees with the reference unless a test changes it."""
    ref = reading(ref_spec)
    starts: list[float] = []
    for e in ref.events:
        if e.syllable is not None:
            starts.append(e.start_s)
    starts += [starts[-1] + GAP * (i + 1) for i in range(len(TEXT.syllables) - len(starts))]
    times = SyllableTimes(syllables=tuple({"start_s": t, "end_s": t + 0.1, "syllable_index": i, "confidence": 1.0}
                                          for i, t in enumerate(starts)), catch_all=())
    current, beads = None, []
    for e in ref.events:
        current = e.syllable if e.syllable is not None else current
        beads.append((e.start_s, current))
    notes = NoteStarts(notes=tuple({"start_s": t, "syllable_index": s, "cause": "syllable_start", "confidence": 1.0}
                                   for t, s in (onsets if onsets is not None else beads)), breaths=())
    track = PitchTrack(hop_s=0.01, f0_hz=(220.0,) * 1500, confidence=(1.0,) * 1500, vibrato=())
    pulse = PulseUnit(source="note_durations", sections=({"start_s": 0.0, "end_s": 15.0, "half_note_s": 0.3,
                                                          "confidence": 1.0},))
    step = StepSize(sections=({"start_s": 0.0, "end_s": 15.0, "step_cents": 150.0, "confidence": 1.0},))
    run = RunFiles(tmp_path, "claude", TEXT, track, times, notes, pulse, step, chain_of(chain_spec))
    return run, ref, starts


def with_time(run: RunFiles, s: int, shift: float) -> RunFiles:
    syllables = tuple(t.model_copy(update={"start_s": t.start_s + shift, "end_s": t.end_s + shift})
                      if t.syllable_index == s else t for t in run.times.syllables)
    return dataclasses.replace(run, times=SyllableTimes(syllables=syllables, catch_all=()))


def with_half(run: RunFiles, half: float) -> RunFiles:
    section = run.pulse.sections[0].model_copy(update={"half_note_s": half})
    return dataclasses.replace(run, pulse=PulseUnit(source="note_durations", sections=(section,)))


def with_step(run: RunFiles, cents: float | None) -> RunFiles:
    section = run.step.sections[0].model_copy(update={"step_cents": cents})
    return dataclasses.replace(run, step=StepSize(sections=(section,)))


def longer(spec, index, length=3):
    s, level, _ = spec[index]
    return [*spec[:index], (s, level, length), *spec[index + 1:]]


def node_of(trace: Trace, s: int) -> str:
    return next(t.node for t in trace.syllables if t.syllable == s)


def checks_of(trace: Trace, s: int) -> dict:
    return {c.node: c for t in trace.syllables if t.syllable == s for c in t.checks}


def test_blame_order_is_fixed():
    assert BLAME_ORDER == ("lyric_aligner", "pitch_contour", "note_onsets", "pulse_unit", "step_size",
                           "hazzat_interpreter")


def test_an_aligner_error_is_blamed_on_the_aligner(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 1))
    trace = trace_phrase(with_time(run, 1, 0.4), "p1", ref, starts)
    assert [t.syllable for t in trace.syllables] == [1]
    assert node_of(trace, 1) == "lyric_aligner" and trace.caused_by == "lyric_aligner"
    check = checks_of(trace, 1)["lyric_aligner"]
    assert check.fired and check.stage_file == "lyric_aligner.out.json"
    assert check.chain[0] == pytest.approx(2.0) and check.reference[0] == pytest.approx(1.6)
    assert check.tolerance == 0.25
    # 0.2 s off is inside the aligner's own window
    near = trace_phrase(with_time(run, 1, 0.2), "p1", ref, starts)
    assert node_of(near, 1) == "hazzat_interpreter"
    # the next syllable's start counts too
    nxt = trace_phrase(with_time(run, 2, 0.4), "p1", ref, starts)
    assert node_of(nxt, 1) == "lyric_aligner"


def test_an_unvoiced_reference_note_is_blamed_on_pitch(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 2))
    # the bead of syllable 2 spans 2.2-2.8 s; its middle 60% is 2.32-2.68 s: leave 2 voiced frames in it
    f0 = [None if 232 <= i < 268 and i not in (240, 250) else 220.0 for i in range(1500)]
    quiet = dataclasses.replace(run, track=PitchTrack(hop_s=0.01, f0_hz=tuple(f0), confidence=(1.0,) * 1500,
                                                      vibrato=()))
    trace = trace_phrase(quiet, "p1", ref, starts)
    assert node_of(trace, 2) == "pitch_contour"
    check = checks_of(trace, 2)["pitch_contour"]
    assert (check.chain, check.stage_file) == (2, "pitch_contour.out.json")
    # three voiced frames are enough
    f0[260] = 220.0
    ok = dataclasses.replace(run, track=PitchTrack(hop_s=0.01, f0_hz=tuple(f0), confidence=(1.0,) * 1500,
                                                   vibrato=()))
    assert node_of(trace_phrase(ok, "p1", ref, starts), 2) == "hazzat_interpreter"


SPLIT = [(0, 0, 2), (1, 1, 2), (2, 2, 1), (None, 2, 1), (3, 3, 2), (4, 4, 2)]


def test_a_missed_or_extra_note_is_blamed_on_onsets(tmp_path):
    # the reference has 2 beads in syllable 2, the onset node 1, the chain 1
    ref_beads = [(1.0, 0), (1.6, 1), (2.2, 2), (3.4, 3), (4.0, 4)]  # no onset at 2.8
    run, ref, starts = make_run(tmp_path, P1, SPLIT, onsets=ref_beads)
    trace = trace_phrase(run, "p1", ref, starts)
    assert node_of(trace, 2) == "note_onsets"
    check = checks_of(trace, 2)["note_onsets"]
    assert check.fired and check.stage_file == "note_onsets.out.json"
    assert check.chain["tokens"] == 1 and check.reference["tokens"] == 2 and check.reference["unmatched_beads"] == 1
    # the onset node has an extra note and the chain has one bead more than the reference
    extra = [(1.0, 0), (1.6, 1), (2.2, 2), (2.8, 2), (3.4, 3), (4.0, 4)]
    run, ref, starts = make_run(tmp_path, SPLIT, P1, onsets=extra)
    trace = trace_phrase(run, "p1", ref, starts)
    assert node_of(trace, 2) == "note_onsets"
    assert checks_of(trace, 2)["note_onsets"].chain["unmatched_onsets"] == 1


def test_an_extra_onset_the_interpreter_merged_is_not_blamed_on_onsets(tmp_path):
    extra = [(1.0, 0), (1.6, 1), (2.2, 2), (2.9, 2), (3.4, 3), (4.0, 4)]
    run, ref, starts = make_run(tmp_path, longer(P1, 2), P1, onsets=extra)
    trace = trace_phrase(run, "p1", ref, starts)
    check = checks_of(trace, 2)["note_onsets"]
    assert not check.fired and check.chain["unmatched_onsets"] == 1
    assert node_of(trace, 2) != "note_onsets"


def test_a_unit_off_by_more_than_20_percent_is_blamed_on_pulse(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 2))
    far = trace_phrase(with_half(run, 0.164), "p1", ref, starts)
    assert node_of(far, 2) == "pulse_unit"
    check = checks_of(far, 2)["pulse_unit"]
    assert check.chain["half_note_s"] == 0.164 and check.reference == 0.3 and check.stage_file == "pulse_unit.out.json"
    assert node_of(trace_phrase(with_half(run, 0.28), "p1", ref, starts), 2) == "hazzat_interpreter"
    # only a length difference counts: a wrong unit with the same lengths blames nobody
    same, ref2, starts2 = make_run(tmp_path, P1)
    assert trace_phrase(with_half(same, 0.164), "p1", ref2, starts2).syllables == ()


def moved(spec, index, level):
    s, _, length = spec[index]
    return [*spec[:index], (s, level, length), *spec[index + 1:]]


def test_a_step_off_or_missing_is_blamed_on_step(tmp_path):
    run, ref, starts = make_run(tmp_path, moved(P1, 2, 3))
    assert node_of(trace_phrase(with_step(run, None), "p1", ref, starts), 2) == "step_size"
    wide = dataclasses.replace(ref, step_cents=113.0)
    trace = trace_phrase(with_step(run, 148.0), "p1", wide, starts)
    assert node_of(trace, 2) == "step_size"
    check = checks_of(trace, 2)["step_size"]
    assert check.chain["step_cents"] == 148.0 and check.reference == 113.0 and check.stage_file == "step_size.out.json"
    near = dataclasses.replace(ref, step_cents=140.0)
    assert node_of(trace_phrase(with_step(run, 148.0), "p1", near, starts), 2) == "hazzat_interpreter"


def test_otherwise_the_interpreter_is_blamed_with_every_check_listed(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 2))
    trace = trace_phrase(run, "p1", ref, starts)
    assert node_of(trace, 2) == "hazzat_interpreter" and trace.caused_by == "hazzat_interpreter"
    checks = next(t for t in trace.syllables if t.syllable == 2).checks
    assert [c.node for c in checks] == list(BLAME_ORDER[:5]) and not any(c.fired for c in checks)
    assert {c.stage_file for c in checks} == {f"{n}.out.json" for n in BLAME_ORDER[:5]}


def test_caused_by_is_the_node_with_most_differing_tokens_ties_upstream(tmp_path):
    # syllable 1: the chain writes an extra note (differing 2), blamed on the aligner by a 0.4 s shift;
    # syllables 3 and 4 differ by one token each
    run, ref, starts = make_run(tmp_path, [(0, 0, 2), (1, 1, 3), (None, 1, 1), (2, 2, 2), (3, 3, 3), (4, 4, 3)])
    run = with_time(run, 1, 0.4)
    trace = trace_phrase(run, "p1", ref, starts)
    assert [(t.syllable, t.node, t.differing_tokens) for t in trace.syllables] == [
        (1, "lyric_aligner", 2), (3, "hazzat_interpreter", 1), (4, "hazzat_interpreter", 1)]
    assert trace.caused_by == "lyric_aligner"
    # the interpreter's syllables weigh 2 + 1 against the aligner's 2
    heavier = [(0, 0, 2), (1, 1, 3), (None, 1, 1), (2, 2, 2), (3, 3, 3), (None, 3, 1), (4, 4, 3)]
    run, ref, starts = make_run(tmp_path, heavier)
    trace = trace_phrase(with_time(run, 1, 0.4), "p1", ref, starts)
    assert [t.differing_tokens for t in trace.syllables] == [2, 2, 1]
    assert trace.caused_by == "hazzat_interpreter"


def test_trace_round_trips_through_json_and_with_causes(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 2))
    trace = trace_phrase(run, "p1", ref, starts)
    assert Trace.from_json(json.loads(json.dumps(trace.to_json()))) == trace
    from hymnstring.contracts import ReviewRecord

    notation = run.string.phrases[0].notation
    other = events_to_notation(reading(P1), TEXT, SOUNDS)
    record = ReviewRecord(format_version=1, fingerprint=TEXT.fingerprint, phrase_id="p1", before=notation, after=other,
                          comment="c", reviewer=STAND_IN, caused_by=None)
    assert with_causes([record], [trace])[0].caused_by == "hazzat_interpreter"
    assert with_causes([record], [])[0].caused_by is None
    settled = {"p1": Settled("p1", "agreement", ref, other, False, ""),
               "p2": Settled("p2", "unreviewed", None, None, None, "")}
    assert trace_all(run, settled, starts) == (trace,)
    accepted = {"p1": Settled("p1", "agreement", ref, other, True, "")}
    assert trace_all(run, accepted, starts) == ()


# -- the whole path: a real run, the settle command, the Done-when check


@pytest.fixture
def case(monkeypatch, tmp_path):
    return make_case(monkeypatch, tmp_path)


def reading_files(case, tmp_path) -> tuple[Path, Path, list[float]]:
    """A and B agree on the true string with syllable 2 of p1 a half note longer, so p1 is corrected."""
    truth = true_values(case.string, SETTINGS)
    starts = [t.start_s for t in truth.syllable_times.syllables]
    onset = {n.syllable_index: n.start_s for n in truth.note_starts.notes}
    files = []
    for name, shift in (("a.json", 0.0), ("b.json", 0.01)):
        phrases = []
        for k, line in enumerate(case.prepared.lines):
            events = []
            for s in range(line.first_syllable, line.last_syllable + 1):
                level = (s - line.first_syllable) % 2
                events.append({"start_s": onset[s] + shift, "kind": "note", "syllable": s, "level": level,
                               "length": 3 if (k == 0 and s == 2) else 2})
            phrases.append({"phrase_id": f"p{k + 1}", "events": events})
        path = tmp_path / name
        path.write_text(json.dumps({"reader": name[0].upper(), "verses": [
            {"verse": 0, "half_note_s": 0.3, "step_cents": 150.0}], "phrases": phrases}), encoding="utf-8")
        files.append(path)
    return files[0], files[1], starts


def settle_args(case, tmp_path, a, b, starts, review, key=None):
    reference = tmp_path / "taps.json"
    reference.write_text(json.dumps({"fingerprint": case.prepared.fingerprint, "taps": starts}), encoding="utf-8")
    packet = tmp_path / "packet"
    packet.mkdir(exist_ok=True)
    for name in ("syllables.json", "phrases.json"):
        (packet / name).write_text("x", encoding="utf-8")
    key = key or tmp_path / "key.json"
    first = ["settle-packet", "--run", str(case.out), "--interpreter", "baseline", "--packet", str(packet),
             "--a", str(a), "--b", str(b), "--out", str(tmp_path / "settling"), "--key", str(key)]
    second = ["settle", "--run", str(case.out), "--interpreter", "baseline", "--a", str(a), "--b", str(b),
              "--key", str(key), "--reference", str(reference), "--out", str(review)]
    return first, second, reference


@pytest.fixture
def settled_run(case, tmp_path):
    assert command.main(cli(case, "--interpreter", "baseline")) == 0
    a, b, starts = reading_files(case, tmp_path)
    review = tmp_path / "review"
    first, second, reference = settle_args(case, tmp_path, a, b, starts, review)
    assert standin_cli.main(first) == 0
    assert standin_cli.main(second) == 0
    return case.out, review, starts, reference


def done_args(run, review, reference):
    return ["done", "--run", str(run), "--interpreter", "baseline", "--review", str(review),
            "--reference", str(reference)]


def copy_of(run: Path, review: Path, tmp_path: Path, name: str) -> tuple[Path, Path]:
    run2, review2 = tmp_path / f"{name}-run", tmp_path / f"{name}-review"
    shutil.copytree(run, run2)
    shutil.copytree(review, review2)
    return run2, review2


def test_settle_cli_writes_labelled_files(settled_run, capsys):
    run, review, starts, reference = settled_run
    records = read_json(review / "corrections.json")
    assert records and all(r["reviewer"] == STAND_IN and r["caused_by"] in BLAME_ORDER for r in records)
    assert {r["phrase_id"] for r in records} == {"p1"}
    assert read_json(review / "traces.json")["label"] == STAND_IN
    assert read_json(review / "settled.json")["label"] == STAND_IN
    traces = read_json(review / "traces.json")["traces"]
    assert [t["phrase_id"] for t in traces] == ["p1"] and traces[0]["caused_by"] == records[0]["caused_by"]
    report = (review / "review_report.txt").read_text(encoding="utf-8").splitlines()
    assert "stand-in, not a cantor" in report[0]
    text = "\n".join(report)
    for needed in ("Acceptance", "Corrections by node", "Pilot", "C's choices by source", "Stand-in string"):
        assert needed in text
    assert "Settled by" in text and "unreviewed" in text
    assert read_json(review / "settled.json")["phrases"]["p1"]["decided_by"] == "agreement"
    assert "Skipped aligner checks (no reference start): none" in text
    capsys.readouterr()
    assert standin_cli.main(done_args(run, review, reference)) == 0
    out = capsys.readouterr().out
    assert "stand-in, not a cantor" in out.splitlines()[0] and "HOLDS" in out.splitlines()[0]


def test_check_done_holds_and_fails(settled_run, tmp_path):
    run, review, starts, reference = settled_run
    report = check_done(run, review, starts, "baseline")
    assert report.holds, report.problems
    assert report.corrections == 1 and report.traced == 1 and not report.unflagged_failures
    assert "stand-in, not a cantor" in report.report_lines()[0]

    # one caused_by set to None
    r1, v1 = copy_of(run, review, tmp_path, "none")
    records = read_json(v1 / "corrections.json")
    records[0]["caused_by"] = None
    (v1 / "corrections.json").write_text(json.dumps(records), encoding="utf-8")
    bad = check_done(r1, v1, starts, "baseline")
    assert not bad.holds and any("p1" in p and "caused_by" in p for p in bad.problems)

    # a cited stage file deleted
    r2, v2 = copy_of(run, review, tmp_path, "deleted")
    (r2 / "pulse_unit.out.json").unlink()
    bad = check_done(r2, v2, starts, "baseline")
    assert not bad.holds and any("p1" in p and "pulse_unit.out.json" in p for p in bad.problems)

    # traces.json edited
    r3, v3 = copy_of(run, review, tmp_path, "edited")
    traces = read_json(v3 / "traces.json")
    traces["traces"][0]["syllables"][0]["differing_tokens"] += 5
    (v3 / "traces.json").write_text(json.dumps(traces), encoding="utf-8")
    bad = check_done(r3, v3, starts, "baseline")
    assert not bad.holds and any("p1" in p and "traces.json" in p for p in bad.problems)

    # a failed phrase whose figure lost its `failed` class
    r4, v4 = copy_of(run, review, tmp_path, "unflagged")
    path = r4 / "baseline" / "round_trip_check.out.json"
    data = read_json(path)
    data["phrases"][0].update(passed=False, errors=["planted failure"])
    path.write_text(json.dumps(data), encoding="utf-8")
    page = r4 / "baseline" / "page.html"
    page.write_text(page.read_text(encoding="utf-8").replace(' class="failed"', ""), encoding="utf-8")
    bad = check_done(r4, v4, starts, "baseline")
    assert not bad.holds and bad.unflagged_failures == ("p1",) and any("p1" in p for p in bad.problems)

    # a reviewer that is not the stand-in
    r5, v5 = copy_of(run, review, tmp_path, "reviewer")
    records = read_json(v5 / "corrections.json")
    records[0]["reviewer"] = "a cantor"
    (v5 / "corrections.json").write_text(json.dumps(records), encoding="utf-8")
    assert not check_done(r5, v5, starts, "baseline").holds


def test_more_than_two_unreviewed_phrases_is_a_problem(settled_run, tmp_path):
    run, review, starts, _ = settled_run
    r, v = copy_of(run, review, tmp_path, "unrev")
    wrapper = read_json(v / "settled.json")
    settled = wrapper["phrases"]
    for pid in ("p1", "p2"):
        settled[pid].update(decided_by="unreviewed", accepted=None, notation=None, reference=None)
    extra = dict(settled["p2"], phrase_id="p3")
    settled["p3"] = extra
    (v / "settled.json").write_text(json.dumps({**wrapper, "phrases": settled}), encoding="utf-8")
    bad = check_done(r, v, starts, "baseline")
    assert any("unreviewed" in p for p in bad.problems)


def test_unlabelled_review_files_are_a_problem(settled_run, tmp_path):
    run, review, starts, _ = settled_run
    for name in ("traces.json", "settled.json"):
        r, v = copy_of(run, review, tmp_path, name)
        data = read_json(v / name)
        del data["label"]
        (v / name).write_text(json.dumps(data), encoding="utf-8")
        bad = check_done(r, v, starts, "baseline")
        assert not bad.holds and any(name in p and "label" in p for p in bad.problems)
        data["label"] = "a cantor"
        (v / name).write_text(json.dumps(data), encoding="utf-8")
        assert not check_done(r, v, starts, "baseline").holds


def test_moves_only_differing_does_not_blame_the_pulse_unit(tmp_path):
    # the syllable differs only in a move, so a wrong unit is no reason to blame the pulse
    run, ref, starts = make_run(tmp_path, moved(P1, 2, 3))
    trace = trace_phrase(with_half(run, 0.164), "p1", ref, starts)
    check = checks_of(trace, 2)["pulse_unit"]
    assert not check.fired and check.chain["lengths_differ"] is False
    assert node_of(trace, 2) == "hazzat_interpreter"


def test_lengths_only_differing_does_not_blame_the_step(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 2))
    for step in (None, 40.0):
        trace = trace_phrase(with_step(run, step), "p1", ref, starts)
        check = checks_of(trace, 2)["step_size"]
        assert not check.fired and check.chain["moves_differ"] is False
        assert node_of(trace, 2) == "hazzat_interpreter"


def test_an_untapped_reference_start_is_a_recorded_skip(tmp_path):
    run, ref, starts = make_run(tmp_path, longer(P1, 1))
    shifted = with_time(run, 1, 0.4)
    gap = [None if i == 1 else t for i, t in enumerate(starts)]
    trace = trace_phrase(shifted, "p1", ref, gap)
    check = checks_of(trace, 1)["lyric_aligner"]
    assert not check.fired and check.skipped and "syllable 1" in check.skipped and check.reference[0] is None
    assert node_of(trace, 1) == "hazzat_interpreter"
    # tapped: not skipped
    assert checks_of(trace_phrase(shifted, "p1", ref, starts), 1)["lyric_aligner"].skipped is None
    # an untapped next syllable is recorded too
    nxt = trace_phrase(run, "p1", ref, [None if i == 2 else t for i, t in enumerate(starts)])
    assert "syllable 2" in checks_of(nxt, 1)["lyric_aligner"].skipped
    assert Trace.from_json(json.loads(json.dumps(trace.to_json()))) == trace


# -- the final wave: M1 (abrupt marks are not step), M2 (a stale review fails), M3 (unreviewed count), I1


def test_an_abrupt_mark_alone_is_not_blamed_on_the_step(tmp_path):
    run, ref, starts = make_run(tmp_path, P1)
    events = tuple(dataclasses.replace(e, abrupt=True) if i == 2 else e for i, e in enumerate(ref.events))
    abrupt = dataclasses.replace(ref, events=events, step_cents=113.0)
    trace = trace_phrase(with_step(run, 148.0), "p1", abrupt, starts)
    assert trace.syllables and node_of(trace, 2) == "hazzat_interpreter"
    assert checks_of(trace, 2)["step_size"].chain["moves_differ"] is False
    # a different size of move still counts
    other = dataclasses.replace(ref, step_cents=113.0)
    moved_run, _, starts2 = make_run(tmp_path, moved(P1, 2, 3))
    assert node_of(trace_phrase(with_step(moved_run, 148.0), "p1", other, starts2), 2) == "step_size"


def test_a_stale_review_fails_done(settled_run, tmp_path):
    run, review, starts, _ = settled_run
    r1, v1 = copy_of(run, review, tmp_path, "stale-accepted")
    wrapper = read_json(v1 / "settled.json")
    wrapper["phrases"]["p1"]["accepted"] = True
    (v1 / "settled.json").write_text(json.dumps(wrapper), encoding="utf-8")
    bad = check_done(r1, v1, starts, "baseline")
    assert not bad.holds and any("p1" in p and "accepted" in p for p in bad.problems)

    r2, v2 = copy_of(run, review, tmp_path, "stale-before")
    records = read_json(v2 / "corrections.json")
    records[0]["before"] = records[0]["before"].replace(":2", ":4", 1)
    (v2 / "corrections.json").write_text(json.dumps(records), encoding="utf-8")
    bad = check_done(r2, v2, starts, "baseline")
    assert not bad.holds and any("p1" in p and "before" in p for p in bad.problems)


def test_done_prints_the_unreviewed_count(settled_run, capsys):
    run, review, starts, reference = settled_run
    capsys.readouterr()
    assert standin_cli.main(done_args(run, review, reference)) == 0
    assert "unreviewed 0" in capsys.readouterr().out


def test_the_report_has_like_for_like_round_trips(settled_run):
    _, review, _, _ = settled_run
    text = (review / "review_report.txt").read_text(encoding="utf-8")
    assert "Stand-in string round trip (joined, as the chain's" in text
    assert "joins dropped" in text and "own step" in text and "retried" in text
    assert text.count("stand-in string") >= 2 and "chain's string" in text
