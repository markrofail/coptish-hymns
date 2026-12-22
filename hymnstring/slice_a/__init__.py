"""Slice A: text prep, pronunciation and the renderer chained, with a check that every syllable sits under its string."""

from hymnstring.slice_a.check import SyllableCheck, check_syllables
from hymnstring.slice_a.run import SliceResult, main, run_slice, work_dir

__all__ = ["SliceResult", "SyllableCheck", "check_syllables", "main", "run_slice", "work_dir"]
