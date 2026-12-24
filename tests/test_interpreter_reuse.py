"""A phrase reviewed on the same recording is written back without a call (Slice D addendum)."""

from hymnstring.contracts import LibraryEntry, ReviewRecord
from hymnstring.contracts.judgement import PhraseApproval
from hymnstring.library import STAND_IN
from hymnstring.nodes.hazzat_interpreter.loop import interpret
from hymnstring.nodes.hazzat_interpreter.prompt import (
    CANTOR_APPROVAL, STAND_IN_APPROVAL, STAND_IN_FIX, reviewed, user_message)
from tests.interpreter_helpers import FakeWriter, given

LINES = ["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"]
FIX = "v ⲟ:4 ^3 2"  # parses, and fails the round trip on this audio
REC, OTHER = "a" * 64, "b" * 64


def fix(after=FIX, recording=REC, reviewer=STAND_IN, phrase="p2"):
    return ReviewRecord(format_version=1, fingerprint="f", phrase_id=phrase, before=LINES[1], after=after,
                        comment="", reviewer=reviewer, caused_by=None, recording=recording)


def ok(notation=LINES[1], recording=REC, reviewer=STAND_IN):
    return PhraseApproval(format_version=1, fingerprint="f", phrase_id="p2", notation=notation, reviewer=reviewer,
                          recording=recording)


def entry(corrections=(), approvals=()):
    return LibraryEntry(fingerprint="f", strings=(), corrections=tuple(corrections), approvals=tuple(approvals))


def data(lib, recording=REC):
    return given(LINES).model_copy(update={"library": lib, "recording": recording})


class NoCalls:
    def write(self, request):
        raise AssertionError("the writer must not be called")


class P1Only(FakeWriter):
    pass


def only_p1():
    return FakeWriter({"p1": [LINES[0]]})


def test_a_same_recording_fix_is_written_without_a_call():
    class W:
        def write(self, request):
            assert request.evidence.phrase_id == "p1"
            return LINES[0]
    interp = interpret(data(entry([fix()])), W())
    result = interp.phrases[1]
    assert interp.string.phrases[1].notation == FIX
    assert result.reused == STAND_IN_FIX and result.tries == () and result.kept
    assert result.parsed and result.passed is False  # the round-trip check ran: this fix fails it


def test_another_recordings_fix_stays_a_hint():
    for recording in (OTHER, None):
        writer = FakeWriter({"p1": [LINES[0]], "p2": [FIX]})
        interp = interpret(data(entry([fix()]), recording), writer)
        assert interp.phrases[1].reused is None
        assert "stand-in correction (not a cantor): v ⲟ:4 ^ 2 → v ⲟ:4 ^3 2" in user_message(writer.requests[1])


def test_a_correction_with_no_recording_is_never_reused():
    writer = FakeWriter({"p1": [LINES[0]], "p2": [FIX]})
    interpret(data(entry([fix(recording=None)])), writer)
    assert len(writer.requests) == 2


def test_a_correction_beats_an_approval():
    assert reviewed(entry([fix()], [ok()]), "p2", REC) == (FIX, STAND_IN_FIX)


def test_the_later_correction_wins():
    later = "v ⲟ:4 ^2 2"
    assert reviewed(entry([fix(), fix(after=later)]), "p2", REC)[0] == later
    assert reviewed(entry([fix(after=later), fix()]), "p2", REC)[0] == FIX
    assert reviewed(entry([fix(), fix(after=later, recording=OTHER)]), "p2", REC)[0] == FIX


def test_an_approval_is_used_when_no_correction_matches():
    e = entry([fix(recording=OTHER)], [ok(), ok(reviewer="cantor-1")])
    assert reviewed(e, "p2", REC) == (LINES[1], CANTOR_APPROVAL)
    assert reviewed(entry(approvals=[ok()]), "p2", REC) == (LINES[1], STAND_IN_APPROVAL)
    interp = interpret(data(entry(approvals=[ok()])), only_p1())
    assert interp.phrases[1].reused == STAND_IN_APPROVAL and interp.phrases[1].passed
    assert interp.string.phrases[1].notation == LINES[1]


def test_nothing_matches():
    assert reviewed(None, "p2", REC) is None and reviewed(entry([fix()]), "p2", None) is None
    assert reviewed(entry([fix()]), "p1", REC) is None and reviewed(entry([fix()]), "p2", OTHER) is None


def test_a_reviewed_notation_that_does_not_fit_the_syllables_is_ignored():
    bad = "ⲁ:2 ^ ⲉ:2 ⲟ:2"  # one syllable too many for p2
    writer = FakeWriter({"p1": [LINES[0]], "p2": [LINES[1]]})
    interp = interpret(data(entry([fix(after=bad)])), writer)
    assert interp.phrases[1].reused is None and len(writer.requests) == 2
