"""Fixes and approvals name their recording (Slice D addendum)."""

import json
from pathlib import Path

import pytest
from library_helpers import EXCERPTS, prepared
from pydantic import ValidationError

from hymnstring.contracts import InterpreterInput
from hymnstring.contracts.judgement import HymnString, LibraryEntry, PhraseApproval, ReviewRecord
from hymnstring.library import Library

FIXTURES = Path(__file__).parent.parent / "fixtures/contracts"
FIX = ReviewRecord.model_validate_json((FIXTURES / "review_record.json").read_text("utf-8"))
TEXT = prepared(EXCERPTS["doxologies-conclusion"])
REC = "a" * 64


def approval(**over) -> PhraseApproval:
    fields = dict(format_version=1, fingerprint="f", phrase_id="p1", notation="2 ^ 2", reviewer="cantor-1",
                  recording=REC)
    return PhraseApproval(**(fields | over))


def test_an_old_library_entry_loads_unchanged():
    fix = json.loads((FIXTURES / "review_record.json").read_text("utf-8"))
    fix.pop("recording")
    old = {"fingerprint": "demo-fingerprint", "strings": [], "corrections": [fix]}
    entry = LibraryEntry.model_validate(old)
    assert entry.approvals == () and entry.corrections[0].recording is None


def test_an_old_interpreter_input_loads_unchanged():
    payload = json.loads((FIXTURES / "interpreter_input.json").read_text("utf-8"))
    payload.pop("recording")
    for fix in payload["library"]["corrections"]:
        fix.pop("recording")
    payload["library"].pop("approvals")
    assert InterpreterInput.model_validate(payload).recording is None


def test_a_correction_may_name_a_recording():
    assert FIX.model_copy(update={"recording": REC}).recording == REC
    with pytest.raises(ValidationError):
        ReviewRecord.model_validate(FIX.model_dump() | {"recording": "A" * 64})


@pytest.mark.parametrize("over", [
    {"notation": "2 ^2"}, {"notation": "1 ^"}, {"recording": "a" * 63}, {"recording": "A" * 64}])
def test_an_approval_refuses_bad_notation_or_recording(over):
    with pytest.raises(ValidationError):
        approval(**over)


def test_an_approval_needs_a_recording():
    with pytest.raises(ValidationError):
        PhraseApproval(format_version=1, fingerprint="f", phrase_id="p1", notation="2 ^ 2", reviewer="r")


def test_an_entry_refuses_another_hymns_approval():
    with pytest.raises(ValidationError):
        LibraryEntry(fingerprint="g", strings=(), corrections=(), approvals=(approval(),))


def test_add_approval_persists_and_lookup_returns_it(tmp_path):
    library = Library(tmp_path)
    entry = library.add_approval(TEXT, approval(fingerprint="ignored"))
    assert entry.approvals[0].fingerprint == TEXT.fingerprint
    again = library.add_approval(TEXT, approval())
    assert again.approvals == entry.approvals
    assert Library(tmp_path).lookup(TEXT).approvals == entry.approvals
