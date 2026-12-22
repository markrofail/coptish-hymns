"""Scoring the pattern miner on the planted set."""

import re
from types import SimpleNamespace

import pytest

from hymnstring.contracts import Patterns
from hymnstring.nodes.pattern_miner import evaluate
from hymnstring.nodes.pattern_miner.evaluate import (
    CLASS,
    Heard,
    fewer_marked,
    hear,
    judge,
    main,
    needed,
    spans_match,
    verdict,
)
from hymnstring.nodes.pattern_miner.planted import PlantedPattern
from tests.miner_helpers import dev_case


def rep(kind, *spans, pid="p"):
    return {
        "pattern_id": pid,
        "kind": kind,
        "seed": "audio",
        "score": 0.9,
        "occurrences": [{"start_s": a, "end_s": b} for a, b in spans],
    }


def reports(*items):
    return Patterns.model_validate({"patterns": list(items)})


def test_class_map():
    assert CLASS == {"exact": "same", "near": "same", "rising": "rising", "falling": "falling"}


def test_spans_match_at_half():
    assert spans_match((0.0, 2.0), (0.0, 1.0))  # IoU 0.5
    assert not spans_match((0.0, 100.0), (0.0, 49.0))  # 0.49
    assert not spans_match((0.0, 1.0), (2.0, 3.0))


P3 = ("exact", ((0.0, 1.0), (2.0, 3.0), (4.0, 5.0)))
P2 = ("near", ((0.0, 1.0), (2.0, 3.0)))


def test_judge_found_needs_two_thirds_and_the_class():
    assert judge([P3], reports(rep("exact", (0, 1), (2, 3)))).found == (True,)  # 2 of 3
    assert judge([P3], reports(rep("exact", (4, 5), (9, 10)))).found == (False,)  # 1 of 3
    assert judge([P2], reports(rep("exact", (0, 1), (2, 3)))).found == (True,)  # k=2, 2 matched
    assert judge([P2], reports(rep("exact", (0, 1), (8, 9)))).found == (False,)  # k=2, 1 matched
    assert judge([P3], reports(rep("rising", (0, 1), (2, 3), (4, 5)))).found == (False,)
    # k=4 needs ceil(8/3)=3
    p4 = ("exact", ((0.0, 1.0), (2.0, 3.0), (4.0, 5.0), (6.0, 7.0)))
    assert judge([p4], reports(rep("exact", (0, 1), (2, 3)))).found == (False,)
    assert judge([p4], reports(rep("exact", (0, 1), (2, 3), (4, 5)))).found == (True,)


def test_judge_kind_right_among_found():
    j = judge([P2], reports(rep("exact", (0, 1), (2, 3))))
    assert j.found == (True,) and j.kind_right == (False,)
    j = judge([P2], reports(rep("near", (0, 1), (2, 3))))
    assert j.kind_right == (True,)


def test_judge_real_needs_every_occurrence():
    assert judge([P3], reports(rep("exact", (0, 1), (2, 3), (50, 51)))).real == (False,)
    assert judge([P3], reports(rep("exact", (0, 1), (2, 3)))).real == (True,)
    assert judge([P3], reports()).real == ()


def test_judge_is_one_to_one():
    # both reported spans overlap the one planted span at (0,1)
    j = judge([P2], reports(rep("exact", (0, 1), (0.1, 1.0))))
    assert j.found == (False,)
    assert j.real == (False,)


def test_hear_runs_a_dev_seed():
    h = hear(3000)
    assert len(h.planted_spans) == len(h.case.planted)
    for spans, p in zip(h.planted_spans, h.case.planted):
        assert len(spans) == len(p.occurrences)
        assert all(a < b for a, b in spans)
    assert len(h.distractor_spans) == len(h.case.distractors)
    assert isinstance(h.reported, Patterns)


def test_cli_prints_and_exits_by_result(capsys):
    code = main(["--first-seed", "3000", "--count", "3"])
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("seeds 3000 to 3002 (3 hymns")
    assert any(re.match(r"found: \d+/\d+ = \d\.\d{3}", ln) for ln in lines)
    assert any(re.match(r"real: \d+/\d+ = \d\.\d{3}", ln) for ln in lines)
    assert any(ln.startswith("kind right among found:") for ln in lines)
    assert any(ln.startswith("distractors reported:") for ln in lines)
    assert any(ln.startswith("background chance") for ln in lines)
    assert any("inside the 3-edit comparison; kept out by the 5/8-note minimums" in ln for ln in lines)
    m = re.fullmatch(r"planted found >= 0.95 and reported real >= 0.95: (\d\.\d{3}) (\d\.\d{3}) (PASS|FAIL)", lines[-1])
    assert m
    assert code == (0 if m.group(3) == "PASS" else 1)


def test_cli_realism_has_no_bar(capsys):
    assert main(["--first-seed", "3000", "--count", "2", "--realism"]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert re.fullmatch(r"realism \(no bar\): found \d\.\d{3}, real \d\.\d{3}", last)


FEWER_SEED = 3016  # the first dev seed (of 3016, 3017, 3021, 3030, 3032, 3035 in 3000-3039) with such a library


def test_cli_prints_the_library_marks_fewer_subset(capsys, monkeypatch):
    monkeypatch.setattr(evaluate, "planted_case", dev_case)
    seed = FEWER_SEED
    assert fewer_marked(dev_case(seed)), f"dev seed {seed} holds no library pattern marking fewer than k copies"
    main(["--first-seed", str(seed), "--count", "1"])
    out = capsys.readouterr().out
    assert re.search(r"library marks fewer copies \(k>=4 rising/falling\), n=\d+: found \d+/\d+", out)


@pytest.mark.parametrize(
    "argv,text",
    [
        (["--first-seed", "2100", "--count", "1"], "seeds below 3000 belong to other milestones"),
        (["--first-seed", "3290", "--count", "20"], "held out: pass --held-out"),
        (["--first-seed", "3000", "--count", "0"], "--count"),
    ],
)
def test_cli_guards(argv, text, capsys):
    assert main(argv) == 2
    captured = capsys.readouterr()
    assert text in captured.err
    assert "Traceback" not in captured.err
    assert captured.out == ""


def test_needed_uses_integer_thirds():
    assert [needed(k) for k in range(2, 8)] == [2, 2, 3, 4, 4, 5]


def test_judge_found_threshold_at_k_5_6_7():
    for k, need in ((5, 4), (6, 4), (7, 5)):
        spans = tuple((2.0 * i, 2.0 * i + 1) for i in range(k))
        at = rep("exact", *spans[:need])
        below = rep("exact", *spans[: need - 1]) if need - 1 >= 2 else None
        assert judge([("exact", spans)], reports(at)).found == (True,), k
        assert judge([("exact", spans)], reports(below)).found == (False,), k


def test_a_report_with_under_two_occurrences_is_not_real():
    class Stub:  # the contract needs two, so stub the shape judge reads
        patterns = (SimpleNamespace(kind="exact", occurrences=()),)

    assert judge([P2], Stub()).real == (False,)


def test_verdict_at_and_around_the_bar():
    assert verdict(0.95, 0.95)
    assert verdict(1.0, 1.0)
    assert not verdict(0.949, 1.0)
    assert not verdict(1.0, 0.949)
    assert verdict(0.951, 0.951)
    assert verdict(19 / 20, 19 / 20)


def test_fewer_marked_reads_the_generator_cover():
    mk = lambda seed, kind, k, marked: PlantedPattern(seed, kind, tuple((i, i + 1) for i in range(k)), marked)
    case = SimpleNamespace(
        planted=(
            mk("library", "rising", 4, 2),  # fewer
            mk("library", "falling", 4, 4),  # all marked
            mk("library", "rising", 3, 2),  # k < 4
            mk("library", "exact", 4, 2),  # not rising or falling
            mk("audio", "rising", 4, 0),  # not library
        )
    )
    assert fewer_marked(case) == [0]


def _stub(monkeypatch, reported_kinds, seen):
    planted = PlantedPattern("audio", "exact", ((0, 5), (6, 11)))

    def fake_hear(seed, realism=False):
        seen.append(seed)
        case = SimpleNamespace(planted=(planted,), library=None, distractors=())
        pats = [rep(k, (0, 1), (2, 3)) for k in reported_kinds]
        return Heard(case, Patterns.model_validate({"patterns": pats}), (((0.0, 1.0), (2.0, 3.0)),), ())

    monkeypatch.setattr(evaluate, "hear", fake_hear)
    monkeypatch.setattr(evaluate, "background_chance", lambda seeds: {})
    monkeypatch.setattr(evaluate, "distractor_closeness", lambda case: [])


def test_cli_fail_exits_one(monkeypatch, capsys):
    seen = []
    _stub(monkeypatch, [], seen)  # nothing reported: found 0.000, real 1.000 (none reported)
    assert main(["--first-seed", "3000", "--count", "2"]) == 1
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.endswith("0.000 1.000 FAIL")
    assert seen == [3000, 3001]


def test_cli_pass_exits_zero(monkeypatch, capsys):
    _stub(monkeypatch, ["exact"], [])
    assert main(["--first-seed", "3000", "--count", "1"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].endswith("1.000 1.000 PASS")


def test_cli_held_out_success_path_is_stubbed(monkeypatch, capsys):
    seen = []
    _stub(monkeypatch, ["exact"], seen)
    assert main(["--first-seed", "3300", "--count", "2", "--held-out"]) == 0
    assert seen == [3300, 3301]
    assert capsys.readouterr().out.startswith("seeds 3300 to 3301")


@pytest.mark.parametrize(
    "argv,text",
    [
        (["--first-seed", "3490", "--count", "11", "--held-out"], "above 3499"),
        (["--first-seed", "3500", "--count", "1"], "above 3499"),
        (["--first-seed", "3000", "--count", "5", "--held-out"], "only for seeds inside 3300"),
        (["--first-seed", "3290", "--count", "20", "--held-out"], "only for seeds inside 3300"),
    ],
)
def test_cli_more_guards(argv, text, capsys):
    assert main(argv) == 2
    assert text in capsys.readouterr().err


def test_choose_seeds_pass(monkeypatch):
    """The in-suite check of the tuned settings (Task 7): seeds 3000-3019, plain, pooled, pass both bars. At tuning
    they gave found 54/54 and real 54/54, at LENGTH_TOL 0.45 as at 0.41 (config.py has the whole choose half)."""
    monkeypatch.setattr(evaluate, "planted_case", dev_case)  # the session's cases, drawn once
    n_found = n_planted = n_real = n_reported = 0
    for seed in range(3000, 3020):
        h = hear(seed)
        j = judge([(p.kind, s) for p, s in zip(h.case.planted, h.planted_spans)], h.reported)
        n_found, n_planted = n_found + sum(j.found), n_planted + len(j.found)
        n_real, n_reported = n_real + sum(j.real), n_reported + len(j.real)
    found, real = n_found / n_planted, n_real / n_reported
    assert found >= 0.95 and real >= 0.95, f"found {n_found}/{n_planted}, real {n_real}/{n_reported}"
    assert verdict(found, real)


def test_background_line_counts_notes_per_walk():
    rate = SimpleNamespace(notes=16500, hymns=150, per_100_notes=0.21, share_with_one=0.21)
    line = evaluate.background_line("gen", rate)
    assert "150 plain walks of 110 notes" in line
    assert "(the planted set redraws any hymn holding one, D11)" in line


def test_closeness_labels_for_prefix_and_contour():
    assert "inside the 3-edit comparison" in evaluate.closeness_label("prefix")
    assert "inside the 3-edit comparison" in evaluate.closeness_label("contour")
    assert evaluate.closeness_label("rhythm") == ""
