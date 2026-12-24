"""Slice D: compare, the Done-when and the honesty figures (stand-in, not a cantor)."""

import json
from pathlib import Path

import pytest

from hymnstring.contracts import HymnString, LibraryEntry
from hymnstring.library import reviewers
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c.standin.readings import STAND_IN, Reading
from hymnstring.slice_c.standin.settle import Settled, corrections
from hymnstring.slice_c.standin.trace import labelled, settled_to_json
from hymnstring.slice_d import __main__ as cli
from hymnstring.slice_d import compare
from hymnstring.slice_d.compare import (
    EVIDENCE,
    Agreement,
    DoneWhen,
    PhraseRow,
    RunCount,
    count_run,
    evidence_differences,
    held_out,
    phrase_rows,
    report_lines,
    retest,
)
from hymnstring.slice_d.folders import SliceDError
from tests.test_slice_c_readings import SOUNDS, TEXT
from hymnstring.slice_c.standin.readings import tokens_of
from hymnstring.slice_c.standin.settle import reading_tokens
from tests.test_slice_c_settle import (
    P1,
    P2,
    decision_file,
    edited,
    make_chain,
    notation,
    own_decision,
    reading,
    reading_file,
)

LIGHT = edited(P1, 2, length=3)  # one syllable differs
HEAVY = [(s, level, 3) for s, level, _ in P2]  # every syllable of p2 differs


def chain_with(p1=P1, p2=P2) -> HymnString:
    return make_chain(p1, p2)


def refs(**spec) -> dict[str, str | None]:
    return spec


def write_review(folder: Path, chain: HymnString, plan: dict[str, str | None], by: dict | None = None) -> Path:
    """plan: phrase -> a reference notation, or None for unreviewed."""
    settled = {}
    for p in chain.phrases:
        ref = plan[p.phrase_id]
        if ref is None:
            settled[p.phrase_id] = Settled(p.phrase_id, "unreviewed", None, None, None, "")
        else:
            from hymnstring.slice_c.standin.readings import tokens_of
            settled[p.phrase_id] = Settled(p.phrase_id, (by or {}).get(p.phrase_id, "adjudicator"), None, ref,
                                           tokens_of(ref) == tokens_of(p.notation), "")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settled.json").write_text(json.dumps(labelled("phrases", settled_to_json(settled))), encoding="utf-8")
    made = [r.model_dump(mode="json") for r in corrections(chain, settled, TEXT)]
    (folder / "corrections.json").write_text(json.dumps(made), encoding="utf-8")
    return folder


def write_run(folder: Path, chain: HymnString, library=None, extra=None) -> Path:
    (folder / "claude").mkdir(parents=True)
    (folder / "text_prep.out.json").write_text(TEXT.model_dump_json(), encoding="utf-8")
    (folder / "claude" / "hazzat_interpreter.out.json").write_text(chain.model_dump_json(), encoding="utf-8")
    for stage in EVIDENCE[1:]:
        (folder / f"{stage}.out.json").write_text(json.dumps({"stage": stage}), encoding="utf-8")
    given = {"text": "same", "patterns": [], "library": library, **(extra or {})}
    (folder / "claude" / "hazzat_interpreter.in.json").write_text(json.dumps(given), encoding="utf-8")
    return folder


def fix_json(reviewer=STAND_IN) -> dict:
    return {"phrase_id": "p1", "reviewer": reviewer, "before": "x", "after": "y"}


def count(**kw) -> RunCount:
    base = dict(phrases=2, corrected=1, unreviewed=0, syllables=12, syllables_accepted=8, tokens_matched=5,
                tokens_slots=9)
    return RunCount(**{**base, **kw})


def counted(tmp_path, name, chain, plan) -> RunCount:
    run = write_run(tmp_path / f"run-{name}", chain)
    return count_run(run, write_review(tmp_path / f"rev-{name}", chain, plan))


def good_plan(chain):
    return {"p1": notation("p1", P1), "p2": notation("p2", P2)}


def test_fewer_phrases_and_no_more_syllables_holds(tmp_path):
    chain = chain_with()
    one = counted(tmp_path, "1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", edited(P2, 1, length=3))})
    two = counted(tmp_path, "2", chain, {"p1": notation("p1", P1), "p2": notation("p2", edited(P2, 1, length=3))})
    assert (one.not_accepted, two.not_accepted) == (2, 1)
    assert one.phrases == 2 and one.syllables == 12 and one.corrected == 2
    assert two.syllables_not_accepted <= one.syllables_not_accepted
    assert DoneWhen(one, two, ()).holds


def test_equal_phrase_counts_do_not_hold():
    assert not DoneWhen(count(), count(syllables_accepted=12), ()).holds


def test_fewer_phrases_but_more_syllables_do_not_hold(tmp_path):
    chain = chain_with()
    one = counted(tmp_path, "1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", edited(P2, 1, length=3))})
    two = counted(tmp_path, "2", chain, {"p1": notation("p1", P1), "p2": notation("p2", HEAVY)})
    assert two.not_accepted < one.not_accepted and two.syllables_not_accepted > one.syllables_not_accepted
    assert not DoneWhen(one, two, ()).holds


def test_an_unreviewed_phrase_counts_as_not_accepted(tmp_path):
    chain = chain_with()
    got = counted(tmp_path, "1", chain, {"p1": None, "p2": notation("p2", P2)})
    assert (got.corrected, got.unreviewed, got.not_accepted) == (0, 1, 1)
    assert got.syllables_not_accepted == 5  # p1's five syllables


def test_corrections_file_must_match_settled(tmp_path):
    chain = chain_with()
    run = write_run(tmp_path / "run", chain)
    review = write_review(tmp_path / "rev", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)})
    (review / "corrections.json").write_text("[]", encoding="utf-8")
    with pytest.raises(SliceDError, match="corrections"):
        count_run(run, review)


def pair(tmp_path, library2=None, extra1=None, extra2=None):
    chain = chain_with()
    return (write_run(tmp_path / "r1", chain, None, extra1),
            write_run(tmp_path / "r2", chain, library2 if library2 is not None else {"corrections": [fix_json()]},
                      extra2))


def test_identical_evidence_has_no_differences(tmp_path):
    assert evidence_differences(*pair(tmp_path)) == []


def test_a_differing_stage_output_voids_the_comparison(tmp_path):
    r1, r2 = pair(tmp_path)
    path = r2 / "note_onsets.out.json"
    path.write_bytes(path.read_bytes() + b" ")
    found = evidence_differences(r1, r2)
    assert "note_onsets" in found
    assert not DoneWhen(count(), count(corrected=0, syllables_accepted=12), tuple(found)).holds


def test_an_interpreter_input_differing_beyond_the_library_voids_it(tmp_path):
    r1, r2 = pair(tmp_path, extra2={"patterns": ["new"]})
    assert "interpreter input differs beyond the library" in evidence_differences(r1, r2)


def test_run1_must_have_read_no_library(tmp_path):
    chain = chain_with()
    r1 = write_run(tmp_path / "r1", chain, {"corrections": [fix_json()]})
    r2 = write_run(tmp_path / "r2", chain, {"corrections": [fix_json()]})
    assert evidence_differences(r1, r2) == ["run 1 read a library"]


def test_run2_needs_a_stand_in_fix_in_its_library(tmp_path):
    r1, r2 = pair(tmp_path, library2={"corrections": [fix_json("Mark")]})
    assert evidence_differences(r1, r2) == ["run 2 read no stand-in fix"]
    r1, r2 = pair(tmp_path / "again", library2={"corrections": [fix_json("Mark"), fix_json()]})
    assert evidence_differences(r1, r2) == []
    assert reviewers.is_stand_in(STAND_IN)


def entry_with(*afters) -> LibraryEntry:
    from hymnstring.contracts import ReviewRecord
    return LibraryEntry(fingerprint=TEXT.fingerprint, strings=(), corrections=tuple(
        ReviewRecord(format_version=1, fingerprint=TEXT.fingerprint, phrase_id=pid, before=notation("p1", P1), after=after,
                     comment="", reviewer=STAND_IN, caused_by=None) for pid, after in afters))


def test_copy_share_and_no_harm_rows(tmp_path):
    chain1 = chain_with()
    fixed = notation("p1", LIGHT)
    chain2 = HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": fixed},
        {"phrase_id": "p2", "direction": "ltr", "notation": "v " + notation("p2", HEAVY)}]})
    r1, r2 = write_run(tmp_path / "r1", chain1), write_run(tmp_path / "r2", chain2)
    # run 1: p1 corrected (reference = LIGHT), p2 accepted; run 2: p1 accepted, p2 corrected (reference = P2)
    v1 = write_review(tmp_path / "v1", chain1, {"p1": fixed, "p2": notation("p2", P2)})
    v2 = write_review(tmp_path / "v2", chain2, {"p1": fixed, "p2": notation("p2", P2)})
    rows = phrase_rows(r1, v1, r2, v2, entry_with(("p1", fixed)), ["p2"])
    assert rows == (PhraseRow("p1", "corrected", "accepted", True, False, True),
                    PhraseRow("p2", "accepted", "corrected", None, True, False))
    lines = "\n".join(report_lines(DoneWhen(count(), count(corrected=0), ()), rows))
    assert "copy share: 1 of 1" in lines
    assert "accepted in run 1 but corrected in run 2: 1 (p2)" in lines
    # a fix whose tokens run 2 does not reproduce is no copy
    other = phrase_rows(r1, v1, r2, v2, entry_with(("p1", notation("p1", edited(P1, 0, length=3)))), [])
    assert other[0].copies_fix is False


def reading_of(specs) -> Reading:
    return Reading("D", {pid: reading(pid, spec) for pid, spec in specs.items()})


def test_held_out_reader_pools_tokens(tmp_path):
    chain1 = chain_with()
    chain2 = chain_with(p1=LIGHT, p2=HEAVY)
    r1, r2 = write_run(tmp_path / "r1", chain1), write_run(tmp_path / "r2", chain2)
    d = reading_of({"p1": LIGHT, "p2": HEAVY})
    got = held_out(r1, r2, d, reading_of({"p1": LIGHT, "p2": P2}), reading_of({"p1": P1, "p2": HEAVY}))
    assert got["run 2"].matched == got["run 2"].slots
    assert got["run 1"].matched < got["run 1"].slots and got["run 1"].matched < got["run 2"].matched
    assert set(got) == {"run 1", "run 2", "A", "B"} and got["A"].slots >= got["A"].matched


def test_retest_counts_same_choices(tmp_path):
    old = decision_file(tmp_path, [{"phrase_id": "p1", "choice": "X", "note": ""},
                                   own_decision("p2", P2),
                                   {"phrase_id": "p3", "choice": "none", "note": ""}], "old.json")
    new = decision_file(tmp_path, [{"phrase_id": "p1", "choice": "Y", "note": ""},
                                   own_decision("p2", P2),
                                   {"phrase_id": "p3", "choice": "none", "note": ""}], "new.json")
    assert retest([old], [new], TEXT) == (2, 3)
    other = decision_file(tmp_path, [own_decision("p2", edited(P2, 1, length=3))], "other.json")
    assert retest([old], [other], TEXT) == (0, 1)


def lines_for(done, **kw):
    rows = (PhraseRow("p1", "corrected", "accepted", True, False),)
    return report_lines(done, rows, **kw)


def test_report_is_labelled_stand_in_and_states_the_circularity():
    holds = lines_for(DoneWhen(count(), count(corrected=0, syllables_accepted=12), ()),
                      held={"run 1": Agreement(3, 9), "run 2": Agreement(9, 9), "A": Agreement(8, 9),
                            "B": Agreement(7, 9)}, retest=(2, 3), round_trip=(13, 15, 16))
    assert holds[0] == "Slice D Done-when (stand-in, not a cantor): HOLDS"
    text = "\n".join(holds)
    assert "label: " + STAND_IN in text
    assert ("Same recording, same stand-in: the saved fixes are the references reader C chose, so this gain is an "
            "upper bound, not evidence that fixes carry to another recording.") in holds
    for needle in ("phrases not accepted", "tokens matched / slots", "evidence check", "copy share",
                   "accepted in run 1 but corrected", "decisions reused", "retest", "held-out reader D",
                   "round trip: run 1 13/16 pass, run 2 15/16 pass"):
        assert needle in text, needle
    void = lines_for(DoneWhen(count(), count(corrected=0), ("note_onsets",)))
    assert void[0].endswith("DOES NOT HOLD") and "note_onsets" in "\n".join(void)


def cli_args(tmp_path, r1, r2, v1, v2, **more):
    args = ["compare", "--run1", str(r1), "--review1", str(v1), "--run2", str(r2), "--review2", str(v2),
            "--library", str(tmp_path / "lib")]
    for key, value in more.items():
        args += [f"--{key}", str(value)]
    return args


def test_compare_cli_exit_codes(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "work"))
    chain = chain_with()
    plan1 = {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)}
    plan2 = {"p1": notation("p1", P1), "p2": notation("p2", P2)}
    r1 = write_run(tmp_path / "r1", chain)
    r2 = write_run(tmp_path / "r2", chain, {"corrections": [fix_json()]})
    for r in (r1, r2):
        (r / "claude" / "round_trip_check.out.json").write_text(
            json.dumps({"steps": [], "phrases": [], "notes": []}), encoding="utf-8")
    v1, v2 = write_review(tmp_path / "v1", chain, plan1), write_review(tmp_path / "v2", chain, plan2)
    out = tmp_path / "out" / "report.txt"
    assert cli.main(cli_args(tmp_path, r1, r2, v1, v2, out=out)) == 0
    assert out.read_text(encoding="utf-8").startswith("Slice D Done-when (stand-in, not a cantor): HOLDS")
    assert "HOLDS" in capsys.readouterr().out
    # run 2 no better: exit 1
    v2b = write_review(tmp_path / "v2b", chain, plan1)
    assert cli.main(cli_args(tmp_path, r1, r2, v1, v2b)) == 1
    # bad input: exit 2, and a refused --out inside work/slice-c
    assert cli.main(cli_args(tmp_path, r1, tmp_path / "missing", v1, v2)) == 2
    assert cli.main(cli_args(tmp_path, r1, r2, v1, v2, out=work_dir() / "slice-c" / "report.txt")) == 2
    assert "slice-c" in capsys.readouterr().err


def test_asked_counts_phrases_c_settled_and_not_reused_in_both_directions(tmp_path):
    chain = chain_with()
    r1, r2 = write_run(tmp_path / "r1", chain), write_run(tmp_path / "r2", chain)
    v1 = write_review(tmp_path / "v1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", edited(P2, 1, length=3))})
    # p1: C settled it and the chain was right (accepted); p2: A and B agreed on a different string (corrected)
    v2 = write_review(tmp_path / "v2", chain, {"p1": notation("p1", P1), "p2": notation("p2", edited(P2, 1, length=3))},
                      by={"p2": "agreement"})
    rows = phrase_rows(r1, v1, r2, v2, None, [])
    assert [(r.phrase_id, r.run2, r.asked) for r in rows] == [("p1", "accepted", True), ("p2", "corrected", False)]
    assert not any(r.asked for r in phrase_rows(r1, v1, r2, v2, None, ["p1"]))  # reused, so not asked
    text = "\n".join(report_lines(DoneWhen(count(), count(corrected=0), ()), rows))
    assert "reused 0, asked 1" in text and "the other 1 phrases" in text


def test_copy_share_counts_only_phrases_that_had_a_fix(tmp_path):
    chain1 = chain_with()
    fixed = notation("p1", LIGHT)
    chain2 = HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": fixed},
        {"phrase_id": "p2", "direction": "ltr", "notation": "v " + notation("p2", P2)}]})
    r1, r2 = write_run(tmp_path / "r1", chain1), write_run(tmp_path / "r2", chain2)
    v1 = write_review(tmp_path / "v1", chain1, {"p1": fixed, "p2": None})  # p2 unreviewed in run 1
    v2 = write_review(tmp_path / "v2", chain2, {"p1": fixed, "p2": notation("p2", P2)})
    rows = phrase_rows(r1, v1, r2, v2, entry_with(("p1", fixed)), [])
    text = "\n".join(report_lines(DoneWhen(count(), count(corrected=0), ()), rows))
    assert "copy share: 1 of 1 newly accepted phrases that had a saved fix copy it exactly (p1)" in text
    assert "newly accepted phrases without a saved fix: 1" in text


def test_a_verdict_without_a_notation_is_refused(tmp_path):
    chain = chain_with()
    run = write_run(tmp_path / "run", chain)
    review = write_review(tmp_path / "rev", chain, good_plan(chain))
    data = json.loads((review / "settled.json").read_text(encoding="utf-8"))
    data["phrases"]["p2"]["notation"] = None
    (review / "settled.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SliceDError, match="p2"):
        count_run(run, review)


def test_corrections_of_the_wrong_content_are_refused(tmp_path):
    chain = chain_with()
    run = write_run(tmp_path / "run", chain)
    review = write_review(tmp_path / "rev", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)})
    stored = json.loads((review / "corrections.json").read_text(encoding="utf-8"))
    stored[0]["after"] = notation("p1", edited(P1, 0, length=3))
    (review / "corrections.json").write_text(json.dumps(stored), encoding="utf-8")
    with pytest.raises(SliceDError, match="does not match"):
        count_run(run, review)


def test_retest_refuses_a_phrase_the_old_files_lack(tmp_path):
    old = decision_file(tmp_path, [{"phrase_id": "p1", "choice": "X", "note": ""}], "old.json")
    new = decision_file(tmp_path, [{"phrase_id": "p1", "choice": "X", "note": ""},
                                   {"phrase_id": "p2", "choice": "X", "note": ""}], "new.json")
    with pytest.raises(SliceDError, match="p2"):
        retest([old], [new], TEXT)


def test_held_out_slots_are_the_longer_of_the_two_pooled_over_d_only(tmp_path):
    chain = chain_with()
    r1, r2 = write_run(tmp_path / "r1", chain), write_run(tmp_path / "r2", chain)
    longer = [*P2, (11, 1, 2)]
    d = reading_of({"p2": longer})  # D read only p2, and wrote one more note than the chain
    a = reading_of({"p1": LIGHT, "p2": P2})  # A's p1 is outside D's phrases and must not count
    got = held_out(r1, r2, d, a, a)
    chain_tokens, d_tokens = tokens_of(chain.phrases[1].notation), reading_tokens(d.phrases["p2"])
    assert len(d_tokens) > len(chain_tokens)
    assert got["run 1"] == got["run 2"] == got["A"] == got["B"] != Agreement(0, 0)
    assert got["run 1"].slots == len(d_tokens)
    assert 0 < got["run 1"].matched <= len(chain_tokens)


def test_the_cli_reads_reused_held_out_and_retest(tmp_path, capsys):
    chain = chain_with()
    plan = {"p1": notation("p1", P1), "p2": notation("p2", P2)}
    r1 = write_run(tmp_path / "r1", chain)
    r2 = write_run(tmp_path / "r2", chain, {"corrections": [fix_json()]})
    for r in (r1, r2):
        (r / "claude" / "round_trip_check.out.json").write_text(
            json.dumps({"steps": [], "phrases": [], "notes": []}), encoding="utf-8")
    v1 = write_review(tmp_path / "v1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)})
    v2 = write_review(tmp_path / "v2", chain, plan)
    reused = tmp_path / "reused.json"
    reused.write_text(json.dumps({"decisions": [{"phrase_id": "p1", "choice": "X", "note": ""}]}), encoding="utf-8")
    specs = {"p1": P1, "p2": P2}
    d = reading_file(tmp_path, "d.json", "D", specs)
    a = reading_file(tmp_path, "a.json", "A", specs, t0=1.01)
    b = reading_file(tmp_path, "b.json", "B", specs, t0=1.02)
    old = decision_file(tmp_path, [{"phrase_id": "p2", "choice": "X", "note": ""}], "old.json")
    new = decision_file(tmp_path, [{"phrase_id": "p2", "choice": "X", "note": ""}], "new.json")
    args = cli_args(tmp_path, r1, r2, v1, v2, reused=reused, a=a, b=b, d=d) + ["--retest-old", str(old),
                                                                                "--retest-new", str(new)]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "reused 1, asked 1" in out
    assert "same choice on 1 of 1 phrases" in out
    slots = len(tokens_of(chain.phrases[0].notation)) + len(tokens_of(chain.phrases[1].notation))
    assert f"run 1 {slots}/{slots}, run 2 {slots}/{slots}, A {slots}/{slots}, B {slots}/{slots}" in out
    # a retest asked about a phrase the old files lack is bad input
    wrong = decision_file(tmp_path, [{"phrase_id": "p1", "choice": "X", "note": ""}], "wrong.json")
    assert cli.main([*args[:-3], str(wrong), "--retest-new", str(new)]) == 2


# ---- Task 10: same-recording reuse ----

SHA1, SHA2 = "a" * 64, "b" * 64


def with_digest(run, sha=SHA1):
    (run / "audio.sha256").write_text(sha + "\n", encoding="utf-8")
    return run


def test_the_evidence_check_ignores_the_recording_field_and_needs_it_to_match_run_1(tmp_path):
    r1, r2 = pair(tmp_path, extra2={"recording": SHA1})
    assert evidence_differences(with_digest(r1), r2) == []
    r1b, r2b = pair(tmp_path / "b", extra2={"recording": SHA2})
    found = evidence_differences(with_digest(r1b), r2b)
    assert len(found) == 1 and "recording" in found[0]
    r1c, r2c = pair(tmp_path / "c", extra2={"recording": SHA1})  # run 1 has no audio.sha256
    assert any("audio.sha256" in f for f in evidence_differences(r1c, r2c))


def test_a_run_2_without_a_recording_is_checked_as_before(tmp_path):
    r1, r2 = pair(tmp_path, extra2={"recording": None})
    assert evidence_differences(r1, r2) == []
    r1b, r2b = pair(tmp_path / "b")
    assert evidence_differences(r1b, r2b) == []


def write_summary(run, labels):
    rows = [{"phrase_id": f"p{i}", "reused": label} for i, label in enumerate(labels, 1)]
    (run / "claude" / "summary.json").write_text(json.dumps({"phrases": rows}), encoding="utf-8")
    return run


def test_reuse_counts_corrections_and_approvals_by_label(tmp_path):
    from hymnstring.nodes.hazzat_interpreter.prompt import (
        CANTOR_APPROVAL, CANTOR_FIX, STAND_IN_APPROVAL, STAND_IN_FIX)
    chain = chain_with()
    run = write_summary(write_run(tmp_path / "r", chain),
                        [STAND_IN_FIX, CANTOR_FIX, STAND_IN_FIX, STAND_IN_APPROVAL, None])
    assert compare.reuse_counts(run) == (5, 3, 1)
    older = write_run(tmp_path / "old", chain)
    (older / "claude" / "summary.json").write_text(json.dumps({"phrases": [{"phrase_id": "p1"}]}), encoding="utf-8")
    assert compare.reuse_counts(older) == (1, 0, 0)


def test_the_report_has_the_reuse_line_after_the_copy_share():
    lines = lines_for(DoneWhen(count(), count(corrected=0, syllables_accepted=12), ()), reuse=(16, 13, 3))
    want = "reused from the library without a call (same recording): 16 of 16 phrases (corrections 13, approvals 3)"
    assert want in lines
    assert lines[lines.index(want) - 1].startswith("copy share:")


def test_compare_cli_prints_the_reuse_line(tmp_path, capsys):
    from hymnstring.nodes.hazzat_interpreter.prompt import STAND_IN_APPROVAL, STAND_IN_FIX
    chain = chain_with()
    r1 = with_digest(write_run(tmp_path / "r1", chain))
    r2 = write_run(tmp_path / "r2", chain, {"corrections": [fix_json()]}, {"recording": SHA1})
    write_summary(r2, [STAND_IN_FIX, STAND_IN_APPROVAL])
    for r in (r1, r2):
        (r / "claude" / "round_trip_check.out.json").write_text(
            json.dumps({"steps": [], "phrases": [], "notes": []}), encoding="utf-8")
    v1 = write_review(tmp_path / "v1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)})
    v2 = write_review(tmp_path / "v2", chain, {"p1": notation("p1", P1), "p2": notation("p2", P2)})
    assert cli.main(cli_args(tmp_path, r1, r2, v1, v2)) == 0
    assert ("reused from the library without a call (same recording): 2 of 2 phrases (corrections 1, approvals 1)"
            in capsys.readouterr().out)


def test_a_missing_summary_is_not_given_without_a_recording_and_an_error_with_one(tmp_path, capsys):
    chain = chain_with()
    assert compare.reuse_counts(write_run(tmp_path / "a", chain)) is None
    assert not compare.names_recording(tmp_path / "a")
    named = write_run(tmp_path / "b", chain, None, {"recording": SHA1})
    assert compare.names_recording(named)
    with pytest.raises(SliceDError, match="summary"):
        compare.reuse_counts(named, required=True)
    r1 = with_digest(write_run(tmp_path / "r1", chain))
    r2 = write_run(tmp_path / "r2", chain, {"corrections": [fix_json()]}, {"recording": SHA1})
    for r in (r1, r2):
        (r / "claude" / "round_trip_check.out.json").write_text(
            json.dumps({"steps": [], "phrases": [], "notes": []}), encoding="utf-8")
    v1 = write_review(tmp_path / "v1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)})
    v2 = write_review(tmp_path / "v2", chain, {"p1": notation("p1", P1), "p2": notation("p2", P2)})
    assert cli.main(cli_args(tmp_path, r1, r2, v1, v2)) == 2


def test_run_1_digest_must_be_64_lowercase_hex(tmp_path):
    for bad in ("zz", SHA1.upper(), None):
        r1, r2 = pair(tmp_path / str(bad), extra2={"recording": SHA1})
        if bad is not None:
            with_digest(r1, bad)
        assert any("audio.sha256" in f for f in evidence_differences(r1, r2))


def test_an_unexpected_error_in_compare_exits_2_not_1(tmp_path, capsys):
    chain = chain_with()
    r1 = with_digest(write_run(tmp_path / "r1", chain))
    r2 = write_run(tmp_path / "r2", chain, {"corrections": [fix_json()]}, {"recording": SHA1})
    (r2 / "claude" / "summary.json").write_text("[]", encoding="utf-8")  # a list, not an object
    for r in (r1, r2):
        (r / "claude" / "round_trip_check.out.json").write_text(
            json.dumps({"steps": [], "phrases": [], "notes": []}), encoding="utf-8")
    v1 = write_review(tmp_path / "v1", chain, {"p1": notation("p1", LIGHT), "p2": notation("p2", P2)})
    v2 = write_review(tmp_path / "v2", chain, {"p1": notation("p1", P1), "p2": notation("p2", P2)})
    assert cli.main(cli_args(tmp_path, r1, r2, v1, v2)) == 2
    assert "Traceback" not in capsys.readouterr().err
