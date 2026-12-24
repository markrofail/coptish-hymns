import pytest

from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c import command
from hymnstring.slice_d.folders import SliceDError, prepare_run, refuse_inside_slice_c

from tests.slice_c_helpers import make_case


@pytest.fixture
def run1(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "work"))
    case = make_case(monkeypatch, tmp_path)
    outcome = command.run_hymn(case.wav, case.hymn, case.out, interpreter="baseline", store=case.store, max_calls=None)
    assert outcome.status == "done"
    return case


def top_files(folder):
    return sorted(p.name for p in folder.iterdir() if p.is_file())


def test_prepare_copies_the_stage_files_only(run1, tmp_path):
    out = tmp_path / "run2"
    names = prepare_run(run1.out, out)
    assert names == tuple(sorted(set(top_files(run1.out)) - {"runs.jsonl"}))
    assert top_files(out) == list(names)
    assert not (out / "baseline").exists()
    for n in names:
        assert (out / n).read_bytes() == (run1.out / n).read_bytes()


def test_prepare_again_is_allowed_unchanged_and_refused_changed(run1, tmp_path):
    out = tmp_path / "run2"
    first = prepare_run(run1.out, out)
    assert prepare_run(run1.out, out) == first
    (out / first[0]).write_bytes(b"changed")
    with pytest.raises(SliceDError, match=first[0]):
        prepare_run(run1.out, out)


def test_prepare_refuses_an_out_inside_slice_c(run1):
    with pytest.raises(SliceDError, match="slice-c"):
        prepare_run(run1.out, work_dir() / "slice-c" / "run2")


def test_refuse_inside_slice_c_allows_outside(run1, tmp_path):
    refuse_inside_slice_c(tmp_path / "x", "out")
    refuse_inside_slice_c(work_dir() / "slice-d" / "x", "out")


def test_a_prepared_folder_reuses_every_audio_stage(run1, tmp_path):
    prepared = tmp_path / "run2"
    prepare_run(run1.out, prepared)
    before = dict(run1.calls)
    assert all(n > 0 for n in before.values())
    outcome = command.run_hymn(run1.wav, run1.hymn, prepared, interpreter="baseline", store=run1.store, max_calls=None)
    assert outcome.status == "done"
    assert run1.calls == before


def test_the_slice_c_guard_ignores_case(run1):
    (work_dir() / "slice-c").mkdir(parents=True, exist_ok=True)
    for variant in ("Slice-C", "SLICE-C"):
        with pytest.raises(SliceDError, match="(?i)slice-c"):
            refuse_inside_slice_c(work_dir() / variant / "x", "--out")
        with pytest.raises(SliceDError, match="(?i)slice-c"):
            refuse_inside_slice_c(work_dir() / variant, "--out")
    with pytest.raises(SliceDError, match="(?i)slice-c"):
        refuse_inside_slice_c(str(work_dir()).upper() + "/slice-c/x", "--out")


def test_the_slice_c_guard_accepts_ordinary_paths_and_lookalikes(run1, tmp_path):
    for ok in (tmp_path / "elsewhere", work_dir() / "slice-d" / "x", work_dir() / "slice-cc" / "x"):
        refuse_inside_slice_c(ok, "--out")


def test_the_slice_c_guard_refuses_a_path_under_a_symlink_to_it(run1, tmp_path):
    (work_dir() / "slice-c").mkdir(parents=True, exist_ok=True)
    link = tmp_path / "link"
    link.symlink_to(work_dir() / "slice-c", target_is_directory=True)
    with pytest.raises(SliceDError, match="(?i)slice-c"):
        refuse_inside_slice_c(link / "x" / "y", "--out")
