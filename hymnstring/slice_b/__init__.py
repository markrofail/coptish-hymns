"""Slice B: synthetic audio through the whole node graph, scored against the known string."""

from hymnstring.slice_b.chain import ChainResult, Heard, default_root, hear, judge, main, run_chain
from hymnstring.slice_b.score import HymnScore, score_hymn, start_error

__all__ = ["ChainResult", "Heard", "HymnScore", "default_root", "hear", "judge", "main", "run_chain", "score_hymn",
           "start_error"]
