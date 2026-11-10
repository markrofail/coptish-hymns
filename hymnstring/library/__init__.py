"""The hymn library: recognising a hymn's text, and keeping hymns."""

from hymnstring.library.match import MIN_SCORE, Comparison, compare, same_hymn, skeleton
from hymnstring.library.store import Found, Library, LibraryError, default_root

__all__ = [
    "MIN_SCORE",
    "Comparison",
    "Found",
    "Library",
    "LibraryError",
    "compare",
    "default_root",
    "same_hymn",
    "skeleton",
]
