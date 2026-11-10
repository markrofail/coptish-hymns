"""The hymn library's store: entries kept per hymn, found by their text."""

import json
import re
from pathlib import Path

import pytest
from library_helpers import EXCERPTS, TWINS, VARIANTS, lines_swapped, prepared, renamed

from hymnstring.contracts.judgement import HymnString, LibraryEntry, ReviewRecord
from hymnstring.contracts.text import PreparedText
from hymnstring.library import Library, LibraryError, compare, default_root, same_hymn, skeleton

FIXTURES = Path(__file__).parent.parent / "fixtures/contracts"
STRING = HymnString.model_validate_json((FIXTURES / "hymn_string.json").read_text("utf-8"))
OTHER_STRING = STRING.model_copy(update={"phrases": (STRING.phrases[0].model_copy(update={"phrase_id": "p2"}),)})
FIX = ReviewRecord.model_validate_json((FIXTURES / "review_record.json").read_text("utf-8"))
RAW = EXCERPTS["doxologies-conclusion"]
TEXT = prepared(RAW)


def hex_of(text) -> str:
    return text.fingerprint.removeprefix("sha256:")


def write_entry(root: Path, text, entry: LibraryEntry) -> Path:
    folder = root / hex_of(text)
    folder.mkdir(parents=True)
    (folder / "entry.json").write_text(entry.model_dump_json(), "utf-8")
    (folder / "text.json").write_text(text.model_dump_json(), "utf-8")
    return folder


def test_empty_and_missing_libraries_find_nothing(tmp_path):
    assert Library(tmp_path).find(TEXT) is None
    assert Library(tmp_path / "nowhere").lookup(TEXT) is None


def test_first_add_creates_the_entry_files(tmp_path):
    entry = Library(tmp_path).add_string(TEXT, STRING)
    folder = tmp_path / hex_of(TEXT)
    assert (folder / "entry.json").is_file() and (folder / "text.json").is_file()
    assert entry.fingerprint == TEXT.fingerprint
    assert entry.strings == (STRING,)
    raw = (folder / "entry.json").read_text("utf-8")
    assert raw.endswith("\n") and "\n  " in raw
    assert LibraryEntry.model_validate_json(raw) == entry


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_every_variant_finds_the_entry(tmp_path, name):
    entry = Library(tmp_path).add_string(TEXT, STRING)
    assert Library(tmp_path).lookup(prepared(VARIANTS[name](RAW))) == entry


@pytest.mark.parametrize("name", sorted(TWINS))
def test_twins_find_nothing(tmp_path, name):
    Library(tmp_path).add_string(TEXT, STRING)
    excerpt, old, new = TWINS[name]
    if excerpt != "doxologies-conclusion":
        library = Library(tmp_path / "other")
        library.add_string(prepared(EXCERPTS[excerpt]), STRING)
    else:
        library = Library(tmp_path)
    assert library.lookup(prepared(renamed(EXCERPTS[excerpt], old, new))) is None


def test_swapped_lines_twin_and_other_excerpts_find_nothing(tmp_path):
    library = Library(tmp_path)
    library.add_string(TEXT, STRING)
    assert library.lookup(prepared(lines_swapped(RAW, EXCERPTS["tenthino"]))) is None
    for name in ("tenthino", "doxologies-introduction"):
        assert library.lookup(prepared(EXCERPTS[name])) is None


def test_a_variant_adds_to_the_same_entry(tmp_path):
    library = Library(tmp_path)
    library.add_string(TEXT, STRING)
    variant = prepared(VARIANTS["typo"](RAW))
    entry = library.add_string(variant, OTHER_STRING)
    assert entry.fingerprint == TEXT.fingerprint
    assert entry.strings == (STRING, OTHER_STRING)
    assert [p.name for p in tmp_path.iterdir()] == [hex_of(TEXT)]
    stored = (tmp_path / hex_of(TEXT) / "text.json").read_text("utf-8")
    assert PreparedText.model_validate_json(stored) == TEXT


def test_the_same_string_twice_is_stored_once(tmp_path):
    library = Library(tmp_path)
    library.add_string(TEXT, STRING)
    assert library.add_string(TEXT, STRING).strings == (STRING,)


def test_correction_from_a_variant_is_stored_under_the_entry(tmp_path):
    library = Library(tmp_path)
    library.add_string(TEXT, STRING)
    variant = prepared(VARIANTS["ei_for_i"](RAW))
    entry = library.add_correction(variant, FIX)
    assert entry.corrections == (FIX.model_copy(update={"fingerprint": TEXT.fingerprint}),)
    saved = (tmp_path / hex_of(TEXT) / "entry.json").read_text("utf-8")
    assert LibraryEntry.model_validate_json(saved) == entry
    assert library.add_correction(variant, FIX).corrections == entry.corrections


def test_correction_on_a_new_hymn_makes_an_entry(tmp_path):
    entry = Library(tmp_path).add_correction(TEXT, FIX)
    assert entry.strings == () and len(entry.corrections) == 1


def test_two_matching_entries_pick_the_best_score_every_time(tmp_path):
    dropped = prepared(VARIANTS["dropped_line"](RAW))
    assert dropped.fingerprint != TEXT.fingerprint
    assert same_hymn(compare(skeleton(TEXT), skeleton(dropped)))  # both entries match, so the choice is real
    for text in (dropped, TEXT):
        write_entry(tmp_path, text, LibraryEntry(fingerprint=text.fingerprint, strings=(), corrections=()))
    for _ in range(2):
        found = Library(tmp_path).find(TEXT)
        assert found.entry.fingerprint == TEXT.fingerprint
        assert found.score == 1.0


def test_ties_go_to_the_smallest_fingerprint(tmp_path):
    # the same text stored under two names scores the same
    other = TEXT.model_copy(update={"fingerprint": "sha256:" + "0" * 64})
    for text in (TEXT, other):
        write_entry(tmp_path, text, LibraryEntry(fingerprint=text.fingerprint, strings=(), corrections=()))
    assert Library(tmp_path).find(TEXT).entry.fingerprint == other.fingerprint


def test_corrupt_entry_json_names_the_file(tmp_path):
    folder = write_entry(tmp_path, TEXT, LibraryEntry(fingerprint=TEXT.fingerprint, strings=(), corrections=()))
    (folder / "entry.json").write_text("{not json", "utf-8")
    with pytest.raises(LibraryError, match="entry.json"):
        Library(tmp_path).find(TEXT)


def test_contract_violating_text_json_names_the_file(tmp_path):
    folder = write_entry(tmp_path, TEXT, LibraryEntry(fingerprint=TEXT.fingerprint, strings=(), corrections=()))
    (folder / "text.json").write_text(json.dumps({"lines": 3}), "utf-8")
    with pytest.raises(LibraryError, match="text.json"):
        Library(tmp_path).find(TEXT)


def test_missing_text_json_names_the_file(tmp_path):
    folder = write_entry(tmp_path, TEXT, LibraryEntry(fingerprint=TEXT.fingerprint, strings=(), corrections=()))
    (folder / "text.json").unlink()
    with pytest.raises(LibraryError, match="text.json"):
        Library(tmp_path).find(TEXT)


def test_fingerprint_directory_mismatch_names_the_file(tmp_path):
    write_entry(tmp_path, TEXT, LibraryEntry(fingerprint="sha256:" + "1" * 64, strings=(), corrections=()))
    with pytest.raises(LibraryError, match="entry.json"):
        Library(tmp_path).find(TEXT)


def test_text_json_fingerprint_must_match_its_folder(tmp_path):
    folder = write_entry(tmp_path, TEXT, LibraryEntry(fingerprint=TEXT.fingerprint, strings=(), corrections=()))
    moved = TEXT.model_copy(update={"fingerprint": "sha256:" + "2" * 64})
    (folder / "text.json").write_text(moved.model_dump_json(), "utf-8")
    with pytest.raises(LibraryError, match="text.json"):
        Library(tmp_path).find(TEXT)


def test_text_json_that_todays_text_prep_refuses_names_the_file(tmp_path):
    folder = write_entry(tmp_path, TEXT, LibraryEntry(fingerprint=TEXT.fingerprint, strings=(), corrections=()))
    stored = json.loads(TEXT.model_dump_json())
    stored["lines"][0]["text"] = "Ⲁ̅ⲃ̅ⲅ̅"  # an abbreviation that isn't in the table, as if removed since
    (folder / "text.json").write_text(json.dumps(stored, ensure_ascii=False), "utf-8")
    with pytest.raises(LibraryError, match=r"text\.json.*older text-prep rules"):
        Library(tmp_path).find(TEXT)


def test_a_fingerprint_that_is_not_a_hash_names_no_folder(tmp_path):
    root = tmp_path / "lib"
    escaping = TEXT.model_copy(update={"fingerprint": "sha256:../escaped"})
    with pytest.raises(LibraryError, match=re.escape("sha256:../escaped")):
        Library(root).add_string(escaping, STRING)
    assert not (tmp_path / "escaped").exists()
    assert not root.exists()


def test_a_new_entry_never_overwrites_one_with_its_fingerprint(tmp_path):
    library = Library(tmp_path)
    library.add_string(TEXT, STRING)
    folder = tmp_path / hex_of(TEXT)
    before = {name: (folder / name).read_text("utf-8") for name in ("entry.json", "text.json")}
    # a different hymn's text, carrying this entry's fingerprint
    impostor = prepared(EXCERPTS["tenthino"]).model_copy(update={"fingerprint": TEXT.fingerprint})
    with pytest.raises(LibraryError, match=re.escape(str(folder / "entry.json"))):
        library.add_correction(impostor, FIX)
    assert {name: (folder / name).read_text("utf-8") for name in before} == before


def test_a_save_leaves_no_temporary_file(tmp_path):
    library = Library(tmp_path)
    library.add_string(TEXT, STRING)
    library.add_correction(TEXT, FIX)
    assert sorted(p.name for p in (tmp_path / hex_of(TEXT)).iterdir()) == ["entry.json", "text.json"]


def test_default_root(monkeypatch):
    monkeypatch.delenv("HYMNSTRING_LIBRARY", raising=False)
    assert default_root() == Path("work/library")
    monkeypatch.setenv("HYMNSTRING_LIBRARY", "/somewhere")
    assert default_root() == Path("/somewhere")
