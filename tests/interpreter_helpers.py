"""Helpers for the interpreter's tests."""

from functools import lru_cache

from hymnstring.contracts import InterpreterInput, MinerInput, SynthSettings
from hymnstring.contracts.judgement import Patterns
from hymnstring.contracts.synth import SynthSection
from hymnstring.nodes.hazzat_interpreter.hymns import Heard, interpreter_hymn, synthetic_sounds
from hymnstring.nodes.pattern_miner import run as miner_run
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.synth import true_values

from tests.miner_helpers import hymn_string


@lru_cache(maxsize=None)
def true_heard(seed: int) -> Heard:
    """What the audio chain would find if it were perfect: the true values, and the miner's patterns on them. No audio."""
    string, settings = interpreter_hymn(seed)
    truth = true_values(string, settings)
    patterns = miner_run(MinerInput(
        text=synthetic_text(string, settings), pitch_track=truth.pitch_track, pulse_unit=truth.pulse_unit,
        note_starts=truth.note_starts, syllable_times=truth.syllable_times, library=None))
    return Heard(truth.pitch_track, truth.note_starts, truth.pulse_unit, truth.step_size, patterns, patterns)


def given(lines: list[str], *, half_note_s=0.3, step_cents=150.0, slope_s=0.08) -> InterpreterInput:
    """The interpreter's input for these phrases sung cleanly, from the true values. No audio."""
    string = hymn_string(lines)
    settings = SynthSettings(
        seed=0, hop_s=0.01, slope_s=slope_s,
        sections=(SynthSection(first_phrase=0, half_note_s=half_note_s, step_cents=step_cents),),
    )
    truth = true_values(string, settings)
    text = synthetic_text(string, settings)
    return InterpreterInput(
        text=text, sounds=synthetic_sounds(string, text), pitch_track=truth.pitch_track,
        pulse_unit=truth.pulse_unit, step_size=truth.step_size, note_starts=truth.note_starts,
        syllable_times=truth.syllable_times, patterns=Patterns(patterns=()),
        library=None, last_try=None, last_report=None,
    )


class FakeWriter:
    """A writer that answers from a script: the next answer for the request's phrase id. Keeps every request."""

    def __init__(self, answers: dict[str, list[str]]):
        self.answers = {phrase_id: list(texts) for phrase_id, texts in answers.items()}
        self.requests = []

    def write(self, request) -> str:
        self.requests.append(request)
        return self.answers[request.evidence.phrase_id].pop(0)
