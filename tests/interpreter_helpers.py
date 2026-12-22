"""Helpers for the interpreter's tests."""

from functools import lru_cache

from hymnstring.contracts import MinerInput
from hymnstring.nodes.hazzat_interpreter.hymns import Heard, interpreter_hymn
from hymnstring.nodes.pattern_miner import run as miner_run
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.synth import true_values


@lru_cache(maxsize=None)
def true_heard(seed: int) -> Heard:
    """What the audio chain would find if it were perfect: the true values, and the miner's patterns on them. No audio."""
    string, settings = interpreter_hymn(seed)
    truth = true_values(string, settings)
    patterns = miner_run(MinerInput(
        text=synthetic_text(string, settings), pitch_track=truth.pitch_track, pulse_unit=truth.pulse_unit,
        note_starts=truth.note_starts, syllable_times=truth.syllable_times, library=None))
    return Heard(truth.pitch_track, truth.note_starts, truth.pulse_unit, truth.step_size, patterns, patterns)
