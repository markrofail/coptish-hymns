"""Fixtures for the review page's tests: the small contract fixtures and a valid fix of them."""

from pathlib import Path

from hymnstring.contracts.judgement import HymnString
from hymnstring.contracts.text import PreparedText

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "contracts"


def fixture_string() -> HymnString:
    return HymnString.model_validate_json((_FIXTURES / "hymn_string.json").read_text("utf-8"))


def fixture_text() -> PreparedText:
    return PreparedText.model_validate_json((_FIXTURES / "prepared_text.json").read_text("utf-8"))


def ascii_fix_of(string: HymnString) -> str:
    """A valid, changed notation for phrase p1: its last note held for 6 instead of 4."""
    notation = string.phrases[0].notation
    assert notation.endswith(" v 4")
    return notation[:-1] + "6"
