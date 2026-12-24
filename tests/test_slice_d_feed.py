import json

import pytest

from hymnstring.contracts import ReviewRecord
from hymnstring.library import STAND_IN, Library, default_root
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c import command
from hymnstring.slice_d.__main__ import main
from hymnstring.slice_d.feed import feed, read_corrections
from hymnstring.slice_d.folders import SliceDError

from tests.slice_c_helpers import make_case, phrase_notation


@pytest.fixture
def run1(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "work"))
    case = make_case(monkeypatch, tmp_path)
    outcome = command.run_hymn(case.wav, case.hymn, case.out, interpreter="baseline", store=case.store, max_calls=None)
    assert outcome.status == "done"
    return case


def record(case, **over):
    before = case.string.phrases[0].notation
    after = phrase_notation(case.prepared, case.sounds, 0, up="v", down="^")
    assert before != after
    fields = dict(format_version=1, fingerprint=case.prepared.fingerprint, phrase_id="p1", before=before, after=after,
                  comment="", reviewer=STAND_IN, caused_by=None)
    fields.update(over)
    return ReviewRecord.model_validate(fields)


def test_feed_saves_stand_in_fixes_through_the_page_path(run1, tmp_path):
    r = record(run1)
    lib = tmp_path / "lib"
    fed = feed(run1.out, [r], lib, interpreter="baseline")
    assert fed.phrases == ("p1",)
    got = Library(lib).lookup(run1.prepared).corrections
    assert len(got) == 1
    c = got[0]
    assert (c.reviewer, c.comment, c.before, c.after, c.caused_by) == (STAND_IN, "", r.before, r.after, None)


def test_feed_twice_saves_once(run1, tmp_path):
    r, lib = record(run1), tmp_path / "lib"
    feed(run1.out, [r], lib, interpreter="baseline")
    feed(run1.out, [r], lib, interpreter="baseline")
    assert len(Library(lib).lookup(run1.prepared).corrections) == 1


def test_feed_refuses_a_fix_not_from_the_stand_in(run1, tmp_path):
    lib = tmp_path / "lib"
    with pytest.raises(SliceDError, match="Mark"):
        feed(run1.out, [record(run1, reviewer="Mark")], lib, interpreter="baseline")
    assert not lib.exists()


def test_feed_refuses_fixes_of_another_run(run1, tmp_path):
    lib = tmp_path / "lib"
    with pytest.raises(SliceDError, match="p1"):
        feed(run1.out, [record(run1, before=phrase_notation(run1.prepared, run1.sounds, 1))], lib, interpreter="baseline")
    assert not lib.exists()


def test_feed_refuses_another_text(run1, tmp_path):
    with pytest.raises(SliceDError, match="fingerprint"):
        feed(run1.out, [record(run1, fingerprint="other")], tmp_path / "lib", interpreter="baseline")


def test_feed_refuses_two_fixes_of_one_phrase(run1, tmp_path):
    lib = tmp_path / "lib"
    with pytest.raises(SliceDError, match="p1"):
        feed(run1.out, [record(run1), record(run1)], lib, interpreter="baseline")
    assert not lib.exists()


def test_feed_refuses_a_bad_second_fix_before_saving_the_first(run1, tmp_path):
    lib = tmp_path / "lib"
    two = [record(run1), record(run1).model_copy(update={"phrase_id": "p2", "before": run1.string.phrases[1].notation, "after": "  "})]
    with pytest.raises(SliceDError, match="p2"):
        feed(run1.out, two, lib, interpreter="baseline")
    assert not lib.exists()


def test_feed_refuses_a_library_inside_the_default(run1):
    for lib in (work_dir() / "library" / "sub", default_root() / "sub"):
        with pytest.raises(SliceDError):
            feed(run1.out, [record(run1)], lib, interpreter="baseline")
        assert not lib.exists()


def test_feed_refuses_the_default_library_and_slice_c(run1):
    for lib in (work_dir() / "library", work_dir() / "slice-c" / "lib"):
        with pytest.raises(SliceDError):
            feed(run1.out, [record(run1)], lib, interpreter="baseline")
        assert not lib.exists()


def test_feed_cli_prints_and_exits_0(run1, tmp_path, capsys):
    f = tmp_path / "corrections.json"
    f.write_text(json.dumps([record(run1).model_dump(mode="json")]), encoding="utf-8")
    assert read_corrections(f)[0].phrase_id == "p1"
    lib = tmp_path / "lib"
    assert main(["feed", "--run", str(run1.out), "--corrections", str(f), "--library", str(lib), "--interpreter", "baseline"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("saved 1 stand-in corrections and 0 stand-in approvals (stand-in, not a cantor) for recording ")


def test_feed_cli_exits_2_on_a_refusal(run1, tmp_path, capsys):
    f = tmp_path / "corrections.json"
    f.write_text(json.dumps([record(run1, reviewer="Mark").model_dump(mode="json")]), encoding="utf-8")
    assert main(["feed", "--run", str(run1.out), "--corrections", str(f), "--library", str(tmp_path / "lib"), "--interpreter", "baseline"]) == 2
    assert capsys.readouterr().err.startswith("error: ")


def test_prepare_cli(run1, tmp_path, capsys):
    out = tmp_path / "run2"
    assert main(["prepare", "--from", str(run1.out), "--out", str(out)]) == 0
    assert "stage files from" in capsys.readouterr().out
    assert main(["prepare", "--from", str(run1.out), "--out", str(work_dir() / "slice-c" / "x")]) == 2


# ---- Task 10: recordings and approvals ----

def settled_file(path, case, accepted=("p2",), notations=None):
    phrases = {}
    for i, p in enumerate(case.string.phrases):
        pid = p.phrase_id
        ok = pid in accepted
        phrases[pid] = {"phrase_id": pid, "decided_by": "adjudicator", "accepted": ok,
                        "notation": (notations or {}).get(pid, p.notation)}
    path.write_text(json.dumps({"label": STAND_IN, "phrases": phrases}), encoding="utf-8")
    return path


def digest(case):
    return (case.out / "audio.sha256").read_text(encoding="utf-8").strip()


def test_feed_sets_the_recording_on_every_fix(run1, tmp_path):
    lib = tmp_path / "lib"
    fed = feed(run1.out, [record(run1)], lib, interpreter="baseline")
    assert fed.approvals == 0
    assert Library(lib).lookup(run1.prepared).corrections[0].recording == digest(run1)


def test_feed_refuses_a_missing_or_bad_digest_before_any_save(run1, tmp_path):
    lib = tmp_path / "lib"
    path = run1.out / "audio.sha256"
    good = path.read_text(encoding="utf-8")
    for bad in ("zz", good.strip().upper(), good.strip()[:-1]):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(SliceDError, match="audio.sha256"):
            feed(run1.out, [record(run1)], lib, interpreter="baseline")
        assert not lib.exists()
    path.unlink()
    with pytest.raises(SliceDError, match="audio.sha256"):
        feed(run1.out, [record(run1)], lib, interpreter="baseline")
    assert not lib.exists()


def test_feed_saves_approvals_only_for_accepted_phrases(run1, tmp_path):
    lib = tmp_path / "lib"
    settled = settled_file(tmp_path / "settled.json", run1, accepted=("p2",))
    fed = feed(run1.out, [record(run1)], lib, interpreter="baseline", approvals=settled)
    assert (fed.approvals, fed.phrases) == (1, ("p1",))
    entry = Library(lib).lookup(run1.prepared)
    assert [(a.phrase_id, a.reviewer, a.recording) for a in entry.approvals] == [("p2", STAND_IN, digest(run1))]
    assert entry.approvals[0].notation == run1.string.phrases[1].notation


def test_feed_refuses_an_approval_that_does_not_parse_or_fit_before_any_save(run1, tmp_path):
    lib = tmp_path / "lib"
    for bad in ("((", run1.string.phrases[0].notation):  # unparseable; another line's notation (wrong syllables)
        settled = settled_file(tmp_path / "settled.json", run1, accepted=("p2",), notations={"p2": bad})
        with pytest.raises(SliceDError, match="p2"):
            feed(run1.out, [record(run1)], lib, interpreter="baseline", approvals=settled)
        assert not lib.exists()


def test_feed_cli_prints_corrections_approvals_and_the_recording(run1, tmp_path, capsys):
    f = tmp_path / "corrections.json"
    f.write_text(json.dumps([record(run1).model_dump(mode="json")]), encoding="utf-8")
    settled = settled_file(tmp_path / "settled.json", run1)
    assert main(["feed", "--run", str(run1.out), "--corrections", str(f), "--library", str(tmp_path / "lib"),
                 "--interpreter", "baseline", "--approvals", str(settled)]) == 0
    assert capsys.readouterr().out.strip() == (
        f"saved 1 stand-in corrections and 1 stand-in approvals (stand-in, not a cantor) for recording "
        f"{digest(run1)[:8]}")


def test_feed_refuses_an_approval_whose_tokens_differ_from_the_chain(run1, tmp_path):
    lib = tmp_path / "lib"
    other = phrase_notation(run1.prepared, run1.sounds, 1, up="v", down="^")  # fits p2's syllables, not the chain
    assert other != run1.string.phrases[1].notation
    settled = settled_file(tmp_path / "settled.json", run1, accepted=("p2",), notations={"p2": other})
    with pytest.raises(SliceDError, match="p2"):
        feed(run1.out, [record(run1)], lib, interpreter="baseline", approvals=settled)
    assert not lib.exists()


def test_feed_refuses_an_accepted_phrase_that_also_has_a_fix(run1, tmp_path):
    lib = tmp_path / "lib"
    settled = settled_file(tmp_path / "settled.json", run1, accepted=("p1",))
    with pytest.raises(SliceDError, match="p1"):
        feed(run1.out, [record(run1)], lib, interpreter="baseline", approvals=settled)
    assert not lib.exists()


def test_feed_refuses_case_variants_of_the_default_library_and_slice_c(run1):
    for lib in (work_dir() / "Library", work_dir() / "LIBRARY" / "sub", work_dir() / "Slice-C" / "lib"):
        with pytest.raises(SliceDError):
            feed(run1.out, [record(run1)], lib, interpreter="baseline")


def test_feed_accepts_an_ordinary_library_next_to_them(run1, tmp_path):
    feed(run1.out, [record(run1)], tmp_path / "libs" / "mine", interpreter="baseline")
