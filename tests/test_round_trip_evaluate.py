import json
from dataclasses import replace

import pytest

from hymnstring.nodes.round_trip_check import evaluate as ev
from hymnstring.nodes.round_trip_check.evaluate import FaultRow, HymnRow, Summary, bars, evaluate_seed, report_lines
from hymnstring.nodes.step_size.evaluate import test_settings as settings_of
from hymnstring.synth import true_values

FLAGGED = {label: True for label, _, _ in ev.SANITY}


def good_summary(inputs="true", realism=False):
    hymns = tuple(HymnRow(s, (), None, False, dict(FLAGGED)) for s in range(10))
    faults = tuple(
        [FaultRow(s, "step1", 3.0, True, False, False) for s in range(10)]
        + [FaultRow(s, "step2", 14.0, True, False, False) for s in range(10)]
        + [FaultRow(s, "drop", 0.0, False, False, False) for s in range(10)]  # size 0: not scored
        + [FaultRow(s, "motif1", 0.0, True, True, True) for s in range(10)]
        + [FaultRow(s, "lyric_drop", None, True, False, False) for s in range(10)])
    return Summary(inputs, realism, hymns, faults)


def verdicts(summary):
    return {label.split(" (")[0]: ok for label, ok in bars(summary)}


def test_a_clean_summary_passes_every_bar():
    assert all(ok for _, ok in bars(good_summary()))
    lines = report_lines(good_summary())
    assert lines[-1] == "Done-when bars: PASS" and not any("FAIL" in line for line in lines)


def test_each_bar_fails_on_its_own():
    s = good_summary()
    base = list(s.faults)

    def with_(**kw):
        return Summary(s.inputs, s.realism, kw.get("hymns", s.hymns), kw.get("faults", tuple(base)))

    broken = {
        "hymn": with_(hymns=(HymnRow(0, ("p1",), None, False, dict(FLAGGED)),) + s.hymns[1:]),
        "two": with_(faults=tuple(FaultRow(0, "step1", 3.0, False, False, False) for _ in range(6)) + tuple(base)),
        "big": with_(faults=tuple(base) + (FaultRow(0, "swap", 12.5, False, False, False),)),
        "motif": with_(faults=tuple(base) + (FaultRow(0, "motif2", 0.0, True, True, False),) * 5),
        "text": with_(faults=tuple(base) + (FaultRow(0, "lyric_dup", None, False, False, False),)),
        "sanity": with_(hymns=(HymnRow(0, (), None, False, dict(FLAGGED, **{"pulse x2": False})),) * 5 + s.hymns[5:]),
    }
    for name, summary in broken.items():
        lines = report_lines(summary)
        failed = [line for line in lines if line.endswith(": FAIL")]
        assert failed and lines[-1] == "Done-when bars: FAIL", name
    assert sum(ok for _, ok in bars(broken["text"])) == len(bars(s)) - 1


def test_node_inputs_demand_that_each_failing_hymn_passes_with_true_inputs():
    traced = HymnRow(3, ("p2",), True, True, dict(FLAGGED))
    untraced = HymnRow(4, ("p2",), False, False, dict(FLAGGED))
    s = good_summary("node")
    ok = Summary("node", False, s.hymns[:3] + (traced,) + s.hymns[4:], s.faults)
    bad = Summary("node", False, s.hymns[:3] + (traced, untraced) + s.hymns[5:], s.faults)
    assert all(v for v in verdicts(ok).values())
    assert not verdicts(bad)[next(k for k in verdicts(bad) if k.startswith("correct hymns failing"))]
    lines = "\n".join(report_lines(ok))
    assert "seed 3: p2; with true inputs: passes (node error); step-suspect caveat on a failing phrase: yes" in lines


def test_masking_by_a_failing_correct_string_is_reported_without_moving_a_bar():
    s = good_summary("node")
    hymns = (HymnRow(0, ("p2",), True, False, dict(FLAGGED)),) + s.hymns[1:]
    faults = s.faults + (
        FaultRow(0, "step1", 15.0, False, False, False, "p2"),  # missed where the correct string fails
        FaultRow(1, "swap", 3.0, False, False, False, "p4"),  # missed where it passes
        FaultRow(0, "motif2", 0.0, False, True, False, "p5"),
    )
    masked = Summary("node", False, hymns, faults)

    lines = report_lines(masked)

    assert [label for label, _ in bars(masked)] == [label for label, _ in bars(Summary("node", False, hymns, faults))]
    assert "  faults >=2: missed 2, 1 of them in a hymn whose correct string fails; over the 9 hymns whose correct " \
           "string passes caught 18/19 (94.7%)" in lines
    assert "  faults >=12: missed 1, 1 of them in a hymn whose correct string fails; over the 9 hymns whose correct " \
           "string passes caught 9/9 (100.0%)" in lines
    assert "  same-section motif: missed 1, 1 of them in a hymn whose correct string fails; over the 9 hymns whose " \
           "correct string passes caught 9/9 (100.0%)" in lines
    assert "  missed: seed 0 step1 size 15.0 at p2; correct string fails with these inputs" in lines
    assert "  missed: seed 0 motif2 at p5; correct string fails with these inputs" in lines
    assert not any("seed 1 swap" in line for line in lines)  # under 12 half notes: counted, not listed
    assert sum(line.startswith("bar ") for line in lines) == len(bars(masked))


def catch_bars(summary):
    """The verdicts of the three fault-catch bars, by their first word after "faults"/"same-section"."""
    out = {}
    for label, ok in bars(summary):
        for key, start in (("two", "faults of 2 "), ("big", "faults of 12 "), ("motif", "same-section motif")):
            if label.startswith(start):
                out[key] = (label, ok)
    return out


def test_with_node_inputs_the_catch_bars_count_only_hymns_whose_correct_string_passes():
    s = good_summary("node")
    hymns = (HymnRow(0, ("p2",), True, False, dict(FLAGGED)),) + s.hymns[1:]  # seed 0 fails: a node error
    hidden = (FaultRow(0, "step1", 3.0, False, False, False, "p2"),) * 3 + (
        FaultRow(0, "step2", 15.0, False, False, False, "p2"),
        FaultRow(0, "motif1", 0.0, False, True, False, "p2"))
    node = Summary("node", False, hymns, s.faults + hidden)

    held = catch_bars(node)

    assert all(ok for _, ok in held.values()) and all(ok for _, ok in bars(node))
    assert held["two"][0] == ("faults of 2 half notes or more caught 18/18 over the 9 hymns whose correct string "
                              "passes (>= 95%); over all hymns 20/24")
    assert held["big"][0] == ("faults of 12 half notes or more caught 9/9 over the 9 hymns whose correct string "
                              "passes (all); over all hymns 10/11")
    assert held["motif"][0] == ("same-section motif faults caught 9/9 over the 9 hymns whose correct string passes "
                                "(>= 99%); over all hymns 10/11")
    # the same misses in a hymn whose correct string passes still fail each bar
    seen = Summary("node", False, hymns, s.faults + tuple(replace(f, seed=1) for f in hidden))
    assert not any(ok for _, ok in catch_bars(seen).values())
    # true inputs are judged over every hymn, as before
    true = Summary("true", False, s.hymns, s.faults + hidden)
    assert not any(ok for _, ok in catch_bars(true).values())
    assert catch_bars(true)["big"][0] == "faults of 12 half notes or more caught 10/11 (all)"


def test_realism_is_reported_not_judged():
    s = good_summary(realism=True)
    flawed = Summary("node", True, (HymnRow(0, ("p1",), False, False, {}),) + s.hymns[1:], s.faults)
    assert bars(flawed) == []
    assert report_lines(flawed)[-1] == "realism: operating point reported, not judged"


def test_main_exit_code_follows_the_bars(monkeypatch, capsys):
    monkeypatch.setattr(ev, "evaluate", lambda *a, **k: good_summary())
    assert ev.main(["--first-seed", "0", "--count", "2"]) == 0
    assert "Done-when bars: PASS" in capsys.readouterr().out
    bad = good_summary()
    monkeypatch.setattr(ev, "evaluate", lambda *a, **k: Summary("true", False, (HymnRow(0, ("p1",), None, False, {}),), bad.faults))
    assert ev.main(["--first-seed", "0", "--count", "2"]) == 1
    monkeypatch.setattr(ev, "evaluate", lambda *a, **k: good_summary(realism=True))
    assert ev.main(["--first-seed", "0", "--count", "2", "--realism"]) == 0


def test_first_seed_has_no_default_and_count_must_be_positive(capsys):
    with pytest.raises(SystemExit) as stop:
        ev.main([])
    assert stop.value.code == 2
    assert ev.main(["--first-seed", "0", "--count", "0"]) == 2
    with pytest.raises(SystemExit):
        ev.main(["--first-seed", "0", "--set", "NOT_A_SETTING=1"])


def test_a_seed_with_cached_inputs_runs_without_audio(tmp_path):
    string, settings = settings_of(0)
    truth = true_values(string, settings)
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "0.json").write_text(json.dumps({"track": truth.pitch_track.model_dump(mode="json"),
                                               "pulse": truth.pulse_unit.model_dump(mode="json"),
                                               "step": truth.step_size.model_dump(mode="json")}))
    row, faults = evaluate_seed(0, False, "node", tmp_path)

    assert row.failing == () and row.passes_with_true is None
    assert all(row.flagged.values())
    assert {f.kind for f in faults} >= {"step1", "drop", "lyric_drop"}
    assert all(f.caught for f in faults if f.kind.startswith("lyric"))
    assert all(f.size is None for f in faults if f.kind.startswith("lyric"))
    assert all(f.caught for f in faults if f.size is not None and f.size >= ev.BIG_HALF_NOTES)
