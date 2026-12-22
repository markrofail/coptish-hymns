"""Scoring the pattern miner on the planted set."""

import re

import pytest

from hymnstring.contracts import Patterns
from hymnstring.nodes.pattern_miner.evaluate import CLASS, hear, judge, main, spans_match
from hymnstring.nodes.pattern_miner.planted import planted_case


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


def test_cli_prints_the_library_marks_fewer_subset(capsys):
    # find a dev seed that holds the ruling-1 case, then evaluate it
    from hymnstring.nodes.pattern_miner.evaluate import fewer_marked

    seed = next(s for s in range(3000, 3040) if fewer_marked(planted_case(s)))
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
