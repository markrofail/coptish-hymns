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
    assert "  faults >=10: missed 1, 1 of them in a hymn whose correct string fails; over the 9 hymns whose correct " \
           "string passes caught 9/9 (100.0%)" in lines
    assert "  same-section motif: missed 1, 1 of them in a hymn whose correct string fails; over the 9 hymns whose " \
           "correct string passes caught 9/9 (100.0%)" in lines
    assert "  missed: seed 0 step1 size 15.0 at p2; correct string fails with these inputs" in lines
    assert "  missed: seed 0 motif2 at p5; correct string fails with these inputs" in lines
    assert not any("seed 1 swap" in line for line in lines)  # under 10 half notes: counted, not listed
    assert sum(line.startswith("bar ") for line in lines) == len(bars(masked))


def catch_bars(summary):
    """The verdicts of the three fault-catch bars, by their first word after "faults"/"same-section"."""
    out = {}
    for label, ok in bars(summary):
        for key, start in (("two", "faults of 2 "), ("big", "faults of 10 "), ("motif", "same-section motif")):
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
    assert held["big"][0] == ("faults of 10 half notes or more caught 9/9 over the 9 hymns whose correct string "
                              "passes (>= 99%); over all hymns 10/11")
    assert held["motif"][0] == ("same-section motif faults caught 9/9 over the 9 hymns whose correct string passes "
                                "(>= 99%); over all hymns 10/11")
    # the same misses in a hymn whose correct string passes still fail each bar
    seen = Summary("node", False, hymns, s.faults + tuple(replace(f, seed=1) for f in hidden))
    assert not any(ok for _, ok in catch_bars(seen).values())
    # true inputs are judged over every hymn, as before
    true = Summary("true", False, s.hymns, s.faults + hidden)
    assert not any(ok for _, ok in catch_bars(true).values())
    assert catch_bars(true)["big"][0] == "faults of 10 half notes or more caught 10/11 (>= 99%)"


def test_with_node_inputs_a_sanity_bar_skips_hymns_whose_given_input_is_already_flagged():
    s = good_summary("node")
    # seeds 0-4: the given step already carries a step-suspect caveat, and scaling it flags nothing;
    # seeds 5-6: the given pulse already has the pulse unit suspect note, and scaling it flags nothing
    broken = dict(FLAGGED, **{"step x1.25": False, "step x0.8": False})
    pulse_broken = dict(FLAGGED, **{"pulse x2": False, "pulse x0.5": False})
    hymns = (tuple(HymnRow(i, (), None, False, dict(broken), step_given_flagged=True) for i in range(5))
             + tuple(HymnRow(i, (), None, False, dict(pulse_broken), pulse_given_flagged=True) for i in (5, 6))
             + s.hymns[7:])
    node = Summary("node", False, hymns, s.faults)

    verdict = dict(bars(node))
    labels = {label.split(" flagged")[0]: label for label in verdict if " flagged in " in label}

    assert all(ok for _, ok in bars(node))
    assert labels["step x1.25"] == ("step x1.25 flagged in 5/5 hymns whose given step is not already flagged "
                                    "(>= 99%); over all hymns 5/10")
    assert labels["pulse x0.5"] == ("pulse x0.5 flagged in 8/8 hymns whose given pulse is not already flagged "
                                    "(>= 99%); over all hymns 8/10")
    assert "given input already flagged: step 5/10, pulse 2/10" in report_lines(node)
    assert "given input already flagged: step 5/10, pulse 2/10" in report_lines(Summary("true", False, hymns, s.faults))
    # a miss in a hymn whose given input is clean still fails the bar
    miss = Summary("node", False, hymns[:9] + (HymnRow(9, (), None, False, dict(FLAGGED, **{"pulse x2": False})),), s.faults)
    assert not all(ok for label, ok in bars(miss) if label.startswith("pulse x2"))
    # true inputs: every hymn counts, the flags of the givens are ignored
    true = Summary("true", False, hymns, s.faults)
    assert not all(ok for label, ok in bars(true) if label.startswith("step x1.25"))
    assert [label for label, _ in bars(true) if label.startswith("step x1.25")] == [
        "step x1.25 flagged in 5/10 hymns (>= 99%)"]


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


def test_the_big_fault_bar_is_the_resolution_the_report_claims():
    from hymnstring.nodes.round_trip_check import config

    assert ev.BIG_HALF_NOTES == config.RESOLUTION_HALF_NOTES == 10
    s = good_summary()
    missed = Summary("true", False, s.hymns, s.faults + (FaultRow(0, "swap", 10.5, False, False, False),))
    assert not catch_bars(missed)["big"][1]
    assert catch_bars(missed)["big"][0].startswith("faults of 10 half notes or more caught")


def cached_seed(tmp_path, seed=0):
    string, settings = settings_of(seed)
    truth = true_values(string, settings)
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / f"{seed}.json").write_text(json.dumps({"track": truth.pitch_track.model_dump(mode="json"),
                                                     "pulse": truth.pulse_unit.model_dump(mode="json"),
                                                     "step": truth.step_size.model_dump(mode="json")}))
    return string


def test_a_text_fault_counts_as_caught_only_through_its_own_phrase(tmp_path, monkeypatch):
    from hymnstring.contracts import RoundTripReport
    from hymnstring.contracts.judgement import PhraseCheck

    string = cached_seed(tmp_path)

    def stub(data):  # every changed string gets a text error on the first phrase only
        bad = data.string.text != string.text
        return RoundTripReport(steps=(), phrases=tuple(
            PhraseCheck(phrase_id=p.phrase_id, passed=not (bad and i == 0), pitch_error_cents=None,
                        errors=("text: x",) if bad and i == 0 else (), caveats=())
            for i, p in enumerate(data.string.phrases)))

    monkeypatch.setattr(ev, "run", stub)
    _, faults = evaluate_seed(0, False, "true", tmp_path)

    text = [f for f in faults if f.kind.startswith("lyric")]
    first = string.phrases[0].phrase_id
    assert any(f.phrase != first for f in text)
    assert all(f.caught == (f.phrase == first) for f in text)


def test_a_crashing_seed_is_a_failing_hymn_that_names_the_seed(tmp_path, monkeypatch):
    def stub(seed, realism, inputs, cache):
        if seed == 1:
            raise RuntimeError("boom")
        return HymnRow(seed, (), None, False, dict(FLAGGED)), []

    monkeypatch.setattr(ev, "evaluate_seed", stub)

    summary = ev.evaluate(range(3), False, "true", 1, tmp_path, {})

    assert [h.seed for h in summary.hymns] == [0, 1, 2]
    crashed = summary.hymns[1]
    assert crashed.failing and "seed 1" in crashed.crash and "RuntimeError" in crashed.crash and "boom" in crashed.crash
    lines = report_lines(summary)
    assert any("crash" in line and "seed 1" in line for line in lines)
    assert not all(ok for _, ok in bars(summary))


def test_the_dev_run_refuses_every_spent_range_and_allows_the_rest(capsys, monkeypatch):
    monkeypatch.setattr(ev, "evaluate", lambda *a, **k: pytest.fail("must not run"))
    for first, count in ((1000, 10), (900, 101), (1799, 1), (0, 2000), (1500, 500),
                         (1800, 200), (2000, 200), (1999, 2), (2199, 1), (2150, 100), (0, 2200)):
        assert ev.main(["--first-seed", str(first), "--count", str(count)]) == 2, (first, count)
        err = capsys.readouterr().err
        assert "1000" in err and "run 2200 to 2399 once" in err
    monkeypatch.setattr(ev, "evaluate", lambda *a, **k: good_summary())
    assert ev.main(["--first-seed", "2200", "--count", "200"]) == 0
    assert ev.main(["--first-seed", "900", "--count", "100"]) == 0


def _two_hundred(crashes=0, failures=0, inputs="true"):
    s = good_summary(inputs)
    rows = [HymnRow(i, (), None, False, dict(FLAGGED)) for i in range(200)]
    for i in range(crashes):
        rows[i] = HymnRow(i, ("crash",), None, False, {}, crash=f"seed {i}: RuntimeError: boom")
    for i in range(crashes, crashes + failures):
        rows[i] = HymnRow(i, ("p1",), None, False, dict(FLAGGED))
    return Summary(inputs, False, tuple(rows), s.faults)


def test_a_crash_fails_the_correct_hymn_bar_even_within_the_allowance():
    for inputs in ("true", "node"):
        one = verdicts(_two_hundred(crashes=1, inputs=inputs))
        key = next(k for k in one if k.startswith("correct hymns failing"))
        assert not one[key], inputs
        assert "no crashes" in next(l for l, _ in bars(_two_hundred(crashes=1, inputs=inputs)))
        none = verdicts(_two_hundred(failures=2, inputs=inputs))
        assert none[next(k for k in none if k.startswith("correct hymns failing"))], inputs


def test_a_catch_bar_with_nothing_to_judge_fails():
    s = good_summary()
    drops = {
        "faults of 2 half notes or more": lambda f: f.kind in ("step1", "step2"),
        f"faults of {ev.BIG_HALF_NOTES} half notes or more": lambda f: f.kind == "step2",
        "same-section motif faults": lambda f: f.motif_eligible,
    }
    for inputs in ("true", "node"):
        for name, drop in drops.items():
            summary = Summary(inputs, False, good_summary(inputs).hymns,
                              tuple(f for f in s.faults if not drop(f)))
            v = verdicts(summary)
            assert not v[next(k for k in v if k.startswith(name))], (inputs, name)


def test_node_input_figures_carry_the_info_lines():
    s = good_summary("node")
    hymns = (HymnRow(0, ("p2", "p3"), True, False, dict(FLAGGED), failing_with_caveat=1),) + s.hymns[1:]
    faults = s.faults + (
        FaultRow(0, "step2", 15.0, False, False, False, "p2", site_fails=True),  # hidden at both levels
        FaultRow(0, "step2", 15.0, False, False, False, "p4", site_fails=False),  # hidden at hymn level only
    )

    lines = report_lines(Summary("node", False, hymns, faults))

    assert "failing phrases of node-error hymns carrying any caveat: 1/2" in lines
    assert ("  faults >=2: judged over 9 hymns, 18 faults; masked at hymn level 4/22, at phrase level instead 1/22; "
            "caught 20/21 at phrase level") in lines
    assert ("  faults >=10: judged over 9 hymns, 9 faults; masked at hymn level 3/12, at phrase level instead 1/12; "
            "caught 10/11 at phrase level") in lines
    assert ("  same-section motif: judged over 9 hymns, 9 faults; masked at hymn level 1/10, at phrase level instead "
            "0/10; caught 10/10 at phrase level") in lines
    assert not any("carrying any caveat" in line for line in report_lines(good_summary("true")))


def test_the_report_counts_hymns_with_an_unconfirmed_step():
    s = good_summary()
    hymns = (HymnRow(0, (), None, False, dict(FLAGGED), unconfirmed=True),) + s.hymns[1:]

    assert "hymns with a step not confirmed (section could not be refitted): 1/10" in report_lines(
        Summary("true", False, hymns, s.faults))


def test_a_sanity_bar_with_no_judged_hymn_fails():
    """An empty set must not pass: with node inputs every hymn's given step already flagged leaves nothing to judge for
    the step bars, and with no hymns at all (either input kind) no sanity bar can hold."""
    s = good_summary("node")
    flagged_step = tuple(HymnRow(i, (), None, False, dict(FLAGGED), step_given_flagged=True) for i in range(10))
    sanity = lambda summary: {label.split(" flagged")[0]: ok for label, ok in bars(summary) if " flagged in " in label}

    node = sanity(Summary("node", False, flagged_step, s.faults))
    assert node["step x1.25"] is False and node["step x0.8"] is False
    assert node["pulse x2"] is True and node["pulse x0.5"] is True
    for inputs in ("true", "node"):
        assert not any(sanity(Summary(inputs, False, (), s.faults)).values())


# ---------------------------------------------------------------- the tolerance bars (owner's decision, 2026-12-22)

def hymns_with(n, failing=0, untraced=0):
    """`n` correct hymns: the first `failing` fail, the first `untraced` of those also with true inputs."""
    return tuple(HymnRow(s, ("p1",) if s < failing else (), (s >= untraced) if s < failing else None, False,
                         dict(FLAGGED)) for s in range(n))


def correct_bar(summary):
    (label, ok), = [(label, ok) for label, ok in bars(summary) if label.startswith("correct hymns failing")]
    return label, ok


@pytest.mark.parametrize("n, failing, holds", [(200, 1, True), (200, 2, True), (200, 3, False), (300, 3, True),
                                                (300, 4, False), (99, 1, False), (99, 0, True)])
def test_with_true_inputs_at_most_one_percent_of_correct_hymns_may_fail(n, failing, holds):
    s = good_summary()
    label, ok = correct_bar(Summary("true", False, hymns_with(n, failing), s.faults))

    assert ok is holds
    assert label == f"correct hymns failing {failing}/{n} (at most 1% of hymns: {n // 100}, and no crashes)"


@pytest.mark.parametrize("n, untraced, holds", [(200, 1, True), (200, 2, True), (200, 3, False), (300, 3, True),
                                                 (300, 4, False), (99, 1, False)])
def test_with_node_inputs_at_most_one_percent_of_hymns_may_fail_untraced(n, untraced, holds):
    s = good_summary("node")
    label, ok = correct_bar(Summary("node", False, hymns_with(n, failing=20, untraced=untraced), s.faults))

    assert ok is holds  # the 20 - untraced traced failures (node errors) do not count
    assert label == (f"correct hymns failing 20/{n}, traced to a node error (pass with true inputs) {20 - untraced}/20, "
                     f"untraced {untraced} (at most 1% of hymns: {n // 100}, and no crashes)")


def big_faults(caught, total=200, seed=1):
    return tuple(FaultRow(seed, "step2", 12.0, k < caught, False, False) for k in range(total))


@pytest.mark.parametrize("caught, holds", [(197, False), (198, True), (199, True)])  # 98.5%, 99%, 99.5% of 200
def test_at_least_99_percent_of_big_faults_must_be_caught_with_true_inputs(caught, holds):
    s = good_summary()
    other = tuple(f for f in s.faults if not (f.size or 0) >= 10)
    label, ok = catch_bars(Summary("true", False, s.hymns, other + big_faults(caught)))["big"]

    assert ok is holds
    assert label == f"faults of 10 half notes or more caught {caught}/200 (>= 99%)"


@pytest.mark.parametrize("caught, holds", [(197, False), (198, True), (199, True)])
def test_at_least_99_percent_of_big_faults_must_be_caught_with_node_inputs_over_passing_hymns(caught, holds):
    s = good_summary("node")
    hymns = (HymnRow(0, ("p2",), True, False, dict(FLAGGED)),) + s.hymns[1:]  # seed 0 fails: a node error
    other = tuple(f for f in s.faults if not (f.size or 0) >= 10)
    hidden = big_faults(0, total=5, seed=0)  # missed where the correct string fails: not judged
    label, ok = catch_bars(Summary("node", False, hymns, other + big_faults(caught) + hidden))["big"]

    assert ok is holds
    assert label == (f"faults of 10 half notes or more caught {caught}/200 over the 9 hymns whose correct string "
                     f"passes (>= 99%); over all hymns {caught}/205")
