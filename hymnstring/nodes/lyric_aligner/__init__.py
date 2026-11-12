"""Lyric aligner: when each known syllable is sung."""

from hymnstring.contracts import AlignerInput, SyllableTimes
from hymnstring.harness import Node
from hymnstring.nodes.lyric_aligner import config
from hymnstring.nodes.lyric_aligner.align import run

NODE = Node("lyric_aligner", AlignerInput, SyllableTimes, run)
