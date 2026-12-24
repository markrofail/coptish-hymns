"""The hymn library: recognising a hymn's text, and keeping hymns."""

from hymnstring.library.match import MIN_SCORE, Comparison, compare, same_hymn, skeleton
from hymnstring.library.reviewers import STAND_IN, is_stand_in
from hymnstring.library.store import Found, Library, LibraryError, default_root

__all__ = [
    "MIN_SCORE",
    "STAND_IN",
    "Comparison",
    "Found",
    "Library",
    "LibraryError",
    "compare",
    "is_stand_in",
    "default_root",
    "same_hymn",
    "skeleton",
]
