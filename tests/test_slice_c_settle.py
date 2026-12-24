"""Slice C stand-in settling (D9, D10): the pilot bar, unlabelled proposals, reader C's decisions, corrections."""

import dataclasses
import json
from fractions import Fraction
from pathlib import Path

import pytest

from hymnstring.contracts import HymnString
from hymnstring.slice_c.standin import __main__ as standin_cli
from hymnstring.slice_c.standin import settle
from hymnstring.slice_c.standin.readings import (
    STAND_IN,
    Event,
    PhraseReading,
    Reading,
    ReadingError,
    events_to_notation,
    tokens_of,
)
from hymnstring.slice_c.standin.settle import (
    PILOT_F1,
    RATIO,
    Settled,
    acceptance,
    corrections,
    note_f1,
    pilot,
    proposals,
    read_decisions,
    settle as settle_phrases,
    settling_key,
    stand_in_string,
    write_settling_packet,
)
from tests.test_slice_c_readings import SOUNDS, TEXT, ly

P1 = [(0, 0, 2), (1, 1, 2), (2, 2, 2), (3, 3, 2), (4, 4, 2)]
P2 = [(5, 0, 2), (6, 1, 2), (7, 0, 2), (8, 1, 2), (9, 0, 2), (10, 1, 2), (11, 0, 2)]


def reading(pid, spec, *, half=0.3, step=150.0, t0=1.0, gap=0.6) -> PhraseReading:
    """A phrase of plain notes: (syllable, level, length) each, one every `gap` seconds."""
    events = tuple(Event(round(t0 + gap * i, 3), "note", s, level, length, False, None)
                   for i, (s, level, length) in enumerate(spec))
    return PhraseReading(pid, events, {}, half, step, True, "")


def edited(spec, index, **change):
    s, level, length = spec[index]
    return [*spec[:index], (s, change.get("level", level), change.get("length", length)), *spec[index + 1:]]


def notation(pid, spec) -> str:
    return events_to_notation(reading(pid, spec), TEXT, SOUNDS)


def make_chain(p1=P1, p2=P2) -> HymnString:
    return HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": notation("p1", p1)},
        {"phrase_id": "p2", "direction": "ltr", "notation": "v " + notation("p2", p2)}]})


def readings(a_spec1=P1, a_spec2=P2, b_spec1=P1, b_spec2=P2) -> tuple[Reading, Reading]:
    return (Reading("A", {"p1": reading("p1", a_spec1), "p2": reading("p2", a_spec2)}),
            Reading("B", {"p1": reading("p1", b_spec1, t0=1.02), "p2": reading("p2", b_spec2, t0=1.02)}))


# -- pilot


def test_note_f1_matches_one_to_one_within_tolerance():
    a = PhraseReading("p1", (Event(1.0, "note", 0, 0, 2, False, None), Event(1.5, "pause", None, None, 1, False, None),
                             Event(2.0, "note", 1, 1, 2, False, None), Event(2.05, "note", None, 1, 1, False, None)),
                      {}, 0.3, 150.0, True, "")
    b = PhraseReading("p1", (Event(1.09, "note", 0, 0, 2, False, None), Event(2.04, "note", 1, 1, 2, False, None),
                             Event(3.0, "note", None, 2, 1, False, None)), {}, 0.3, 150.0, True, "")
    # pauses are left out; 2.0 and 2.05 both lie within 0.10 of 2.04, but only the nearest (2.05) takes it
    assert note_f1(a, b) == (2, 3, 3)
    assert note_f1(a, b, tolerance_s=0.05) == (1, 3, 3)  # 1.0-1.09 is too far; 2.05-2.04 matches
    assert note_f1(b, a) == (2, 3, 3)


def pilot_pair(*, shifted: int, unit: float = 0.3, step: float = 150.0):
    """Ten beads in p1 each; `shifted` of B's are moved far enough to miss."""
    spec = [(i, i % 2, 2) for i in range(5)]
    a = reading("p1", spec)
    b = reading("p1", spec, half=unit, step=step)
    events = tuple(e if i >= shifted else dataclasses.replace(e, start_s=e.start_s + 0.3) for i, e in enumerate(b.events))
    return (Reading("A", {"p1": a}), Reading("B", {"p1": PhraseReading("p1", events, {}, unit, step, True, "")}))


def test_pilot_bar():
    assert (PILOT_F1, RATIO) == (0.80, 1.2)
    # 4 of 5 beads match: F1 = 0.80 exactly; unit and step ratios of 1.2
    a, b = pilot_pair(shifted=1, unit=0.36, step=180.0)
    result = pilot(a, b, ("p1",))
    assert result.f1 == pytest.approx(0.80)
    assert result.unit_ratio == pytest.approx(1.2) and result.step_ratio == pytest.approx(1.2)
    assert result.passes
    assert 0 < result.tokens_matched <= result.tokens_slots
    # one more bead missed: F1 0.6
    assert not pilot(*pilot_pair(shifted=2), ("p1",)).passes
    # F1 0.79: 79 of 100 beads
    many = [(i, i % 2, 2) for i in range(100)]
    a79 = reading("p1", many, gap=0.5)
    b79 = reading("p1", many, gap=0.5)
    moved = tuple(e if i >= 21 else dataclasses.replace(e, start_s=e.start_s + 0.2) for i, e in enumerate(b79.events))
    r79 = pilot(Reading("A", {"p1": a79}), Reading("B", {"p1": PhraseReading("p1", moved, {}, 0.3, 150.0, True, "")}),
                ("p1",))
    assert r79.f1 == pytest.approx(0.79) and not r79.passes
    # a unit ratio of 1.21 fails with a perfect F1
    assert not pilot(*pilot_pair(shifted=0, unit=0.363), ("p1",)).passes
    assert pilot(*pilot_pair(shifted=0, unit=0.36), ("p1",)).passes


def test_pilot_tokens_agree_with_notation_tokens():
    a, _ = readings(a_spec1=edited(P1, 2, level=0, length=3))
    ph = a.phrases["p1"]
    assert settle.reading_tokens(ph) == tokens_of(events_to_notation(ph, TEXT, SOUNDS))
    rich = PhraseReading("p1", (
        Event(1.0, "note", 0, 0, 2, False, None), Event(1.6, "vibrato", 1, 2, 2, True, None),
        Event(2.2, "pause", None, None, 1, False, None), Event(2.5, "note", 2, 1, 2, True, None),
        Event(3.0, "fast", 3, 1, None, False, 1), Event(3.1, "fast", 4, 0, None, False, 1),
        Event(3.3, "fast", None, 0, None, True, 1)), {1: 2}, 0.3, 150.0, True, "")
    assert settle.reading_tokens(rich) == tokens_of(events_to_notation(rich, TEXT, SOUNDS))
    assert ("fast", Fraction(2, 3)) in settle.reading_tokens(rich)


# -- proposals


def test_proposals_are_distinct_unlabelled_and_seeded(tmp_path):
    chain = make_chain()
    a, b = readings(b_spec1=edited(P1, 2, length=3))
    shown = proposals(chain, a, b, TEXT, SOUNDS)
    assert len(shown["p1"]) == 2  # A and chain agree; B differs
    both = next(p for p in shown["p1"] if "chain" in p.sources)
    assert both.sources == frozenset({"A", "chain"}) and both.reading is a.phrases["p1"]
    other = next(p for p in shown["p1"] if p is not both)
    assert other.sources == frozenset({"B"}) and other.reading is b.phrases["p1"]
    assert {p.label for p in shown["p1"]} <= {"X", "Y", "Z"} and len({p.label for p in shown["p1"]}) == 2
    assert len(shown["p2"]) == 1 and shown["p2"][0].sources == frozenset({"A", "B", "chain"})
    again = proposals(chain, a, b, TEXT, SOUNDS)
    assert {k: [(p.label, p.notation) for p in v] for k, v in again.items()} == \
           {k: [(p.label, p.notation) for p in v] for k, v in shown.items()}
    # the order depends on the salt: some salt in a small set swaps p1's labels
    labels = {tuple(p.notation for p in sorted(proposals(chain, a, b, TEXT, SOUNDS, salt=f"s{i}")["p1"],
                                               key=lambda p: p.label)) for i in range(12)}
    assert len(labels) == 2
    # only chain: the proposal's reading is None
    c2, d2 = readings(a_spec1=edited(P1, 1, length=3), b_spec1=edited(P1, 3, length=3))
    lone = [p for p in proposals(chain, c2, d2, TEXT, SOUNDS)["p1"] if p.sources == frozenset({"chain"})]
    assert len(lone) == 1 and lone[0].reading is None
    # B's reading when A is not a source
    assert all(p.reading is not None for p in proposals(chain, c2, d2, TEXT, SOUNDS)["p1"] if "chain" not in p.sources)


def test_packet_holds_no_sources_and_leaves_out_agreement(tmp_path):
    chain = make_chain()
    a, b = readings(b_spec1=edited(P1, 2, length=3))  # p1 differs; p2: A, B and chain agree
    packet = tmp_path / "packet"
    packet.mkdir()
    for name in ("phrase-p1.png", "phrase-p2.png", "phrase-p1.svg", "syllables.json", "phrases.json", "READER.md"):
        (packet / name).write_text("x", encoding="utf-8")
    out = tmp_path / "settling"
    key = tmp_path / "key" / "key.json"
    shown = write_settling_packet(chain, a, b, TEXT, SOUNDS, packet, out, key)
    assert set(shown) == {"p1"}
    written = (out / "proposals.json").read_text(encoding="utf-8")
    data = json.loads(written)
    assert set(data) == {"p1"} and all(set(row) == {"label", "notation"} for row in data["p1"])
    for word in ("chain", '"A"', '"B"', "source"):
        assert word not in written
    names = {p.name for p in out.iterdir()}
    assert {"phrase-p1.png", "phrase-p2.png", "syllables.json", "phrases.json", "proposals.json",
            "ADJUDICATOR.md", "manifest.json"} <= names
    assert "READER.md" not in names
    assert STAND_IN in (out / "manifest.json").read_text(encoding="utf-8")
    assert "stand-in, not a cantor" in (out / "ADJUDICATOR.md").read_text(encoding="utf-8")
    keyed = json.loads(key.read_text(encoding="utf-8"))
    assert set(keyed["p1"]) == {p["label"] for p in data["p1"]}
    assert sorted(sorted(v["sources"]) for v in keyed["p1"].values()) == [["A", "chain"], ["B"]]
    assert "READER" not in json.dumps(sorted(names))


def test_a_key_inside_the_packet_is_refused(tmp_path):
    chain = make_chain()
    a, b = readings()
    packet = tmp_path / "packet"
    packet.mkdir()
    out = tmp_path / "settling"
    with pytest.raises(settle.SettleError, match="key"):
        write_settling_packet(chain, a, b, TEXT, SOUNDS, packet, out, out / "sub" / "key.json")
    assert not out.exists()


# -- decisions and settling


def keyed(shown, a, b) -> dict:
    """The key `settle-packet` would have written: the phrases C was shown, with each label's sources."""
    return settling_key({pid: rows for pid, rows in shown.items() if not settle._agree(a, b, pid)})


def decision_file(tmp_path, decisions, name="c.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"adjudicator": "C", "decisions": decisions}), encoding="utf-8")
    return path


def own_decision(pid, spec, **more) -> dict:
    r = reading(pid, spec)
    return {"phrase_id": pid, "choice": "own", "note": "own reading", "half_note_s": 0.3, "step_cents": 150.0,
            "events": [{"start_s": e.start_s, "kind": "note", "syllable": e.syllable, "level": e.level,
                        "length": e.length, "abrupt": False} for e in r.events], **more}


def test_read_decisions(tmp_path):
    chain = make_chain()
    a, b = readings(a_spec1=edited(P1, 1, length=3), b_spec1=edited(P1, 2, length=3),
                    a_spec2=edited(P2, 0, length=3), b_spec2=edited(P2, 1, length=3))
    shown = proposals(chain, a, b, TEXT, SOUNDS)
    label = shown["p1"][0].label
    path = decision_file(tmp_path, [{"phrase_id": "p1", "choice": label, "note": "fits"},
                                    own_decision("p2", edited(P2, 2, level=3))])
    got = read_decisions([path], TEXT, shown)
    assert got["p1"].choice == label and got["p1"].reading is None and got["p1"].note == "fits"
    assert got["p2"].choice == "own" and got["p2"].reading.half_note_s == 0.3
    none = read_decisions([decision_file(tmp_path, [{"phrase_id": "p1", "choice": "none", "note": "blurred"},
                                                    {"phrase_id": "p2", "choice": "none", "note": ""}], "n.json")],
                          TEXT, shown)
    assert none["p1"].choice == "none"
    for bad, text in (([{"phrase_id": "p1", "choice": "W", "note": ""}, {"phrase_id": "p2", "choice": "none"}], "label"),
                      ([{"phrase_id": "p1", "choice": "none"}], "p2"),
                      ([{"phrase_id": "p9", "choice": "none"}], "p9")):
        with pytest.raises(ReadingError, match=text):
            read_decisions([decision_file(tmp_path, bad, "bad.json")], TEXT, shown)
    with pytest.raises(ReadingError, match="twice|already"):
        read_decisions([path, path], TEXT, shown)


def test_settle_rules(tmp_path):
    chain = make_chain()
    # p1: A and B agree with each other, not with the chain; p2: they differ from each other
    a_spec1 = edited(P1, 3, length=3)
    a, b = readings(a_spec1=a_spec1, b_spec1=a_spec1, a_spec2=edited(P2, 1, length=3), b_spec2=edited(P2, 4, length=3))
    shown = proposals(chain, a, b, TEXT, SOUNDS)
    got = settle_phrases(chain, a, b, shown, {}, TEXT, SOUNDS, key=keyed(shown, a, b))
    # agreement: A's reading, rejected against the chain
    p1 = got["p1"]
    assert (p1.decided_by, p1.reference, p1.accepted) == ("agreement", a.phrases["p1"], False)
    assert tokens_of(p1.notation) == tokens_of(notation("p1", a_spec1))
    # no decision: unreviewed
    assert (got["p2"].decided_by, got["p2"].reference, got["p2"].notation, got["p2"].accepted) == \
           ("unreviewed", None, None, None)
    # agreement with the chain: accepted
    same_a, same_b = readings()
    ok = settle_phrases(chain, same_a, same_b, proposals(chain, same_a, same_b, TEXT, SOUNDS), {}, TEXT, SOUNDS,
                        key={})
    assert (ok["p1"].accepted, ok["p2"].accepted, ok["p1"].decided_by) == (True, True, "agreement")
    # C picks the proposal that holds the chain: accepted, no reference needed
    by_source = {p.sources: p for p in shown["p2"]}
    chain_proposal = by_source[frozenset({"chain"})]
    decisions = read_decisions([decision_file(tmp_path, [{"phrase_id": "p2", "choice": chain_proposal.label,
                                                          "note": "the chain is right"}])],
                               TEXT, {"p2": shown["p2"]})
    chosen = settle_phrases(chain, a, b, shown, decisions, TEXT, SOUNDS, key=keyed(shown, a, b))["p2"]
    assert (chosen.decided_by, chosen.accepted, chosen.reference, chosen.note) == \
           ("adjudicator", True, None, "the chain is right")
    assert tokens_of(chosen.notation) == tokens_of(chain.phrases[1].notation)
    # C picks A's: not accepted, reference A's reading
    a_proposal = by_source[frozenset({"A"})]
    decisions = read_decisions([decision_file(tmp_path, [{"phrase_id": "p2", "choice": a_proposal.label,
                                                          "note": "A is right"}], "a.json")], TEXT, {"p2": shown["p2"]})
    chosen = settle_phrases(chain, a, b, shown, decisions, TEXT, SOUNDS, key=keyed(shown, a, b))["p2"]
    assert (chosen.accepted, chosen.reference) == (False, a.phrases["p2"])
    # own: C's reading; accepted when its tokens equal the chain's
    decisions = read_decisions([decision_file(tmp_path, [own_decision("p2", P2)], "o.json")], TEXT, {"p2": shown["p2"]})
    chosen = settle_phrases(chain, a, b, shown, decisions, TEXT, SOUNDS, key=keyed(shown, a, b))["p2"]
    assert (chosen.decided_by, chosen.accepted, chosen.reference is decisions["p2"].reading) == ("adjudicator", True, True)
    decisions = read_decisions([decision_file(tmp_path, [own_decision("p2", edited(P2, 6, level=5))], "o2.json")],
                               TEXT, {"p2": shown["p2"]})
    assert settle_phrases(chain, a, b, shown, decisions, TEXT, SOUNDS, key=keyed(shown, a, b))["p2"].accepted is False
    # none
    decisions = read_decisions([decision_file(tmp_path, [{"phrase_id": "p2", "choice": "none", "note": "unclear"}],
                                              "n.json")], TEXT, {"p2": shown["p2"]})
    nothing = settle_phrases(chain, a, b, shown, decisions, TEXT, SOUNDS, key=keyed(shown, a, b))["p2"]
    assert (nothing.decided_by, nothing.accepted, nothing.notation, nothing.note) == ("unreviewed", None, None, "unclear")


# -- corrections, acceptance, the string


def one_wrong(tmp_path, spec1=None):
    """Chain P1/P2; A and B agree on a p1 with syllable 3 a half note longer; p2 as the chain."""
    chain = make_chain()
    spec = spec1 or edited(P1, 3, length=3)
    a, b = readings(a_spec1=spec, b_spec1=spec)
    shown = proposals(chain, a, b, TEXT, SOUNDS)
    return chain, a, b, settle_phrases(chain, a, b, shown, {}, TEXT, SOUNDS, key=keyed(shown, a, b))


def test_corrections_are_labelled_review_records(tmp_path):
    chain, a, b, got = one_wrong(tmp_path)
    fixes = corrections(chain, got, TEXT)
    assert [f.phrase_id for f in fixes] == ["p1"]  # p2 is accepted
    fix = fixes[0]
    assert fix.before == chain.phrases[0].notation
    assert fix.reviewer == STAND_IN and fix.caused_by is None and fix.fingerprint == TEXT.fingerprint
    assert fix.comment == "stand-in: readers A and B agree"
    assert fix.after == got["p1"].notation  # p1 has no join
    # a join on the chain's phrase is kept: "v " + the reference's flat notation
    spec = edited(P2, 2, length=3)
    a2, b2 = readings(a_spec2=spec, b_spec2=spec)
    got2 = settle_phrases(chain, a2, b2, proposals(chain, a2, b2, TEXT, SOUNDS), {}, TEXT, SOUNDS,
                           key={})
    fix2 = corrections(chain, got2, TEXT)[0]
    assert fix2.phrase_id == "p2" and fix2.after == "v " + got2["p2"].notation
    assert fix2.after.startswith("v ") and fix2.before.startswith("v ")
    # C's note becomes the comment
    shown = proposals(chain, a, b, TEXT, SOUNDS)
    decided = {"p1": Settled("p1", "adjudicator", None, got["p1"].notation, False, "the leap is higher")}
    assert corrections(chain, decided, TEXT)[0].comment == "stand-in: the leap is higher"
    # none for accepted, unreviewed and the rest
    quiet = {"p1": Settled("p1", "unreviewed", None, None, None, ""),
             "p2": Settled("p2", "agreement", None, got["p1"].notation, True, "")}
    assert corrections(chain, quiet, TEXT) == ()
    assert shown  # (proposals are unaffected)


def test_acceptance_counts_syllables(tmp_path):
    chain, a, b, got = one_wrong(tmp_path)
    figures = acceptance(chain, got, TEXT)
    # p1 has 5 syllables, one changed; p2 has 7, none: both are reviewed
    assert (figures.phrases_reviewed, figures.phrases_accepted) == (2, 1)
    assert (figures.syllables_reviewed, figures.syllables_accepted) == (12, 11)
    assert 0 < figures.tokens_matched < figures.tokens_slots
    # only the phrase with a reference counts
    partial = {"p1": got["p1"], "p2": Settled("p2", "unreviewed", None, None, None, "")}
    f2 = acceptance(chain, partial, TEXT)
    assert (f2.phrases_reviewed, f2.phrases_accepted, f2.syllables_reviewed, f2.syllables_accepted) == (1, 0, 5, 4)
    assert f2.tokens_slots == len(tokens_of(chain.phrases[0].notation))


def test_stand_in_string_reports_an_invalid_assembly(tmp_path):
    p1 = "#1[{}2 ^ {}2] ^ {}2 ^ {}2 ^ {}2".format(*(ly(i) for i in range(5)))
    p2 = "v3 #1+1[{}2 ^ {}2] ^ {}2 v {}2 ^ {}2 v {}2 ^ {}2".format(*(ly(i) for i in range(5, 12)))
    chain = HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": p1},
        {"phrase_id": "p2", "direction": "ltr", "notation": p2}]})
    flat_p1 = notation("p1", edited(P1, 3, length=3))
    # replacing p2 only is valid
    flat_p2 = notation("p2", P2)
    ok, why = stand_in_string(chain, {"p2": Settled("p2", "agreement", None, flat_p2, False, "")})
    assert isinstance(ok, HymnString) and why == ""
    assert ok.phrases[1].notation == "v3 " + flat_p2 and ok.phrases[0].notation == p1
    # replacing p1 removes the plain use that p2's shifted use needs
    string, reason = stand_in_string(chain, {"p1": Settled("p1", "agreement", None, flat_p1, False, "")})
    assert string is None and "#1" in reason and "p2" in reason
    # accepted and unreviewed phrases are not replaced
    same, _ = stand_in_string(chain, {"p1": Settled("p1", "agreement", None, p1, True, "")})
    assert same == chain


# -- command line


def run_folder(tmp_path, chain) -> Path:
    run = tmp_path / "run"
    (run / "claude").mkdir(parents=True)
    (run / "text_prep.out.json").write_text(TEXT.model_dump_json(), encoding="utf-8")
    (run / "pronunciation.out.json").write_text(SOUNDS.model_dump_json(), encoding="utf-8")
    (run / "claude" / "hazzat_interpreter.out.json").write_text(chain.model_dump_json(), encoding="utf-8")
    return run


def reading_file(tmp_path, name, reader, specs, **unit) -> Path:
    rs = {pid: reading(pid, spec, **unit) for pid, spec in specs.items()}
    data = {"reader": reader, "verses": [{"verse": 0, "half_note_s": 0.3, "step_cents": 150.0}], "phrases": [
        {"phrase_id": pid, "events": [{"start_s": e.start_s, "kind": "note", "syllable": e.syllable, "level": e.level,
                                       "length": e.length} for e in r.events]} for pid, r in rs.items()]}
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_pilot_command(tmp_path, capsys):
    run = run_folder(tmp_path, make_chain())
    a = reading_file(tmp_path, "a.json", "A", {"p1": P1, "p2": P2})
    b = reading_file(tmp_path, "b.json", "B", {"p1": P1, "p2": P2}, t0=1.01)
    assert standin_cli.main(["pilot", "--run", str(run), "--a", str(a), "--b", str(b),
                                "--phrases", "p1", "p2"]) == 0
    assert "PASS" in capsys.readouterr().out
    far = reading_file(tmp_path, "far.json", "B", {"p1": P1}, t0=1.35, gap=0.5)
    assert standin_cli.main(["pilot", "--run", str(run), "--a", str(a), "--b", str(far),
                                "--phrases", "p1"]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_settle_packet_command(tmp_path, capsys):
    chain = make_chain()
    run = run_folder(tmp_path, chain)
    packet = tmp_path / "packet"
    packet.mkdir()
    for name in ("phrase-p1.png", "phrase-p2.png", "syllables.json", "phrases.json"):
        (packet / name).write_text("x", encoding="utf-8")
    spec = edited(P1, 3, length=3)
    a = reading_file(tmp_path, "a.json", "A", {"p1": spec, "p2": P2})
    b = reading_file(tmp_path, "b.json", "B", {"p1": P1, "p2": P2})
    out, key = tmp_path / "settling", tmp_path / "key.json"
    args = ["settle-packet", "--run", str(run), "--interpreter", "claude", "--packet", str(packet),
            "--a", str(a), "--b", str(b), "--out", str(out), "--key", str(key)]
    assert standin_cli.main(args) == 0
    assert set(json.loads((out / "proposals.json").read_text(encoding="utf-8"))) == {"p1"}
    assert key.exists()
    bad = [*args[:-1], str(tmp_path / "settling" / "inside.json")]
    assert standin_cli.main(bad) == 2
    assert "key" in capsys.readouterr().err


# -- fix round 1: the key, one canonical rendering, the pilot's phrase set


def test_settle_resolves_labels_through_the_key_and_refuses_a_changed_reader(tmp_path):
    chain = make_chain()
    a, b = readings(b_spec1=edited(P1, 2, length=3))
    packet = tmp_path / "packet"
    packet.mkdir()
    for name in ("syllables.json", "phrases.json"):
        (packet / name).write_text("x", encoding="utf-8")
    key_path = tmp_path / "key.json"
    shown = write_settling_packet(chain, a, b, TEXT, SOUNDS, packet, tmp_path / "settling", key_path)
    key = settle.read_key(key_path)
    chain_label = next(p.label for p in shown["p1"] if "chain" in p.sources)
    decisions = {"p1": settle.Decision(chain_label, None, "ok")}
    full = proposals(chain, a, b, TEXT, SOUNDS)
    got = settle_phrases(chain, a, b, full, decisions, TEXT, SOUNDS, key=key)
    assert got["p1"].accepted is True
    # B's file changes after the packet was written: p1's proposals differ, so the labels cannot be trusted
    b2 = Reading("B", {**b.phrases, "p1": reading("p1", edited(P1, 4, length=3), t0=1.02)})
    with pytest.raises(settle.SettleError, match="phrase p1"):
        settle_phrases(chain, a, b2, proposals(chain, a, b2, TEXT, SOUNDS), decisions, TEXT, SOUNDS, key=key)
    # a phrase that now agrees (or newly disagrees) is also refused
    b3 = Reading("B", {**b.phrases, "p2": reading("p2", edited(P2, 1, length=3), t0=1.02)})
    with pytest.raises(settle.SettleError, match="phrase p2"):
        settle_phrases(chain, a, b3, proposals(chain, a, b3, TEXT, SOUNDS), decisions, TEXT, SOUNDS, key=key)


FAST_PHRASE = [(0, 0, None), (1, 0, None), (2, 0, None), (3, 0, None), (4, 1, 2)]


def fast_reading(groups) -> PhraseReading:
    events = [Event(1.0 + 0.3 * i, "fast", i, 0, None, False, group) for i, group in enumerate(groups)]
    events.append(Event(2.5, "note", 4, 1, 2, False, None))
    return PhraseReading("p1", tuple(events), {g: 1 for g in set(groups)} | ({1: 2} if len(set(groups)) == 1 else {}),
                         0.3, 150.0, True, "")


def test_every_proposal_is_written_the_same_way_whoever_wrote_it():
    # the chain writes four fast notes as one `>2{}` group, the readers as one `>2{}` (A) and two `>1{}` (B)
    chain_text = f">2{{{ly(0)}* {ly(1)}* {ly(2)}* {ly(3)}*}} ^ {ly(4)}2"
    chain = HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": chain_text},
        {"phrase_id": "p2", "direction": "ltr", "notation": "v " + notation("p2", P2)}]})
    one = fast_reading([1, 1, 1, 1])
    two = fast_reading([1, 1, 2, 2])
    a = Reading("A", {"p1": one, "p2": reading("p2", P2)})
    b = Reading("B", {"p1": two, "p2": reading("p2", P2)})
    own = {events_to_notation(r, TEXT, SOUNDS) for r in (one, two)}
    assert len(own) == 2 and f">2{{{ly(0)}*" in events_to_notation(one, TEXT, SOUNDS)  # raw writings differ
    shown = proposals(chain, a, b, TEXT, SOUNDS)
    assert len(shown["p1"]) == 1 and shown["p1"][0].sources == frozenset({"A", "B", "chain"})  # same tokens
    text = shown["p1"][0].notation
    for raw in (events_to_notation(one, TEXT, SOUNDS), events_to_notation(two, TEXT, SOUNDS), chain_text):
        assert settle._canonical_text(raw, "p1", TEXT, SOUNDS) == text
    # a reader-only proposal is written the way the chain's is: no `>2{}` group survives from A's own writing
    longer = dataclasses.replace(one, events=(*one.events[:-1], dataclasses.replace(one.events[-1], length=3)))
    c = Reading("A", {"p1": longer, "p2": reading("p2", edited(P2, 3, length=3))})
    d = Reading("B", {"p1": two, "p2": reading("p2", P2)})
    mixed = proposals(chain, c, d, TEXT, SOUNDS)
    assert {len(rows) for rows in mixed.values()} == {2}
    assert f">2{{{ly(0)}*" in events_to_notation(longer, TEXT, SOUNDS)
    for pid, rows in mixed.items():
        for proposal in rows:
            assert settle._canonical_text(proposal.notation, pid, TEXT, SOUNDS) == proposal.notation
            assert ">2{" not in proposal.notation
    alone = next(p for p in mixed["p1"] if p.sources == frozenset({"A"}))
    assert alone.notation == text.removesuffix("2") + "3"  # the same writing as the chain's, bar the last length


def test_pilot_needs_phrases_and_says_which_it_ran_on(tmp_path, capsys):
    a, b = readings()
    with pytest.raises(settle.SettleError, match="at least one"):
        pilot(a, b, ())
    run = run_folder(tmp_path, make_chain())
    fa = reading_file(tmp_path, "a.json", "A", {"p1": P1, "p2": P2})
    fb = reading_file(tmp_path, "b.json", "B", {"p1": P1, "p2": P2}, t0=1.01)
    with pytest.raises(SystemExit) as stopped:
        standin_cli.main(["pilot", "--run", str(run), "--a", str(fa), "--b", str(fb), "--phrases"])
    assert stopped.value.code == 2
    capsys.readouterr()
    assert standin_cli.main(["pilot", "--run", str(run), "--a", str(fa), "--b", str(fb), "--phrases", "p1"]) == 0
    out = capsys.readouterr().out
    assert "pilot phrases: p1 (NOT the real pilot, which is p1 p2 p3 p4)" in out and "PASS" in out
    assert standin_cli.main(["pilot", "--run", str(run), "--a", str(fa), "--b", str(fb), "--phrases", "p1", "p2", "p3",
                             "p4"]) == 2  # the fixture has no p3: a clear error, not a pass
    assert "p3" in capsys.readouterr().err


def test_the_settling_packet_must_be_a_new_folder(tmp_path):
    chain = make_chain()
    a, b = readings()
    packet = tmp_path / "packet"
    packet.mkdir()
    with pytest.raises(settle.SettleError, match="new folder"):
        write_settling_packet(chain, a, b, TEXT, SOUNDS, packet, packet, tmp_path / "key.json")
