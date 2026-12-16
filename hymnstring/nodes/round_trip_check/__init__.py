"""Round-trip check: compares the string with the recording and the text.

So far it does the text check only: the string's written syllables against the text's, exactly. When they differ
the phrases with a difference fail and the pitch is not checked; when they match every phrase passes with a
caveat that the pitch redraw is not built yet.
"""

from hymnstring.contracts import RoundTripInput, RoundTripReport
from hymnstring.contracts.judgement import PhraseCheck, StepCheck
from hymnstring.harness import Node
from hymnstring.nodes.round_trip_check.text import text_errors
from hymnstring.notation import parse_hymn

NOT_BUILT = "pitch not checked: the redraw is not built yet"
MISMATCH = "pitch not checked: the string's syllables don't match the text"


def run(data: RoundTripInput) -> RoundTripReport:
    errors = text_errors(parse_hymn(data.string.text), data.text)
    caveat = MISMATCH if errors else NOT_BUILT
    phrases = tuple(
        PhraseCheck(phrase_id=phrase.phrase_id, passed=index not in errors, pitch_error_cents=None,
                    errors=tuple(errors.get(index, ())), caveats=() if index in errors else (caveat,))
        for index, phrase in enumerate(data.string.phrases)
    )
    steps = tuple(
        StepCheck(start_s=s.start_s, end_s=s.end_s, estimated_cents=s.step_cents, drift_cents=None)
        for s in data.step_size.sections
    ) if errors else ()
    return RoundTripReport(steps=steps, phrases=phrases, notes=(MISMATCH,) if errors else ())


NODE = Node("round_trip_check", RoundTripInput, RoundTripReport, run)
