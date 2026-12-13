import pytest

from hymnstring.contracts import GroundTruth
from hymnstring.contracts.audio import NoteStarts
from hymnstring.contracts.base import TimeSpan
from hymnstring.nodes.note_onsets.evaluate import breaths_inside_text, main


def span(a, b):
    return TimeSpan(start_s=a, end_s=b)


def test_breaths_inside_text_drops_a_trailing_rest():
    spans = (span(0.5, 0.8), span(2.0, 2.5), span(0.0, 0.1))

    assert breaths_inside_text(spans, 0.2, 2.0) == [span(0.5, 0.8)]


def test_main_needs_a_subcommand():
    with pytest.raises(SystemExit) as stop:
        main([])
    assert stop.value.code == 2
