import numpy as np

from hymnstring.contracts import GroundTruth, HymnString, SynthSettings
from hymnstring.contracts.synth import SynthSection
from hymnstring.synth import synthesise


def string_of(text):
    """The HymnString for `p1 ltr: ...` lines."""
    phrases = []
    for line in text.split("\n"):
        head, notation = line.split(": ", 1)
        phrase_id, direction = head.split()
        phrases.append({"phrase_id": phrase_id, "direction": direction, "notation": notation})
    return HymnString.model_validate({"format_version": 1, "phrases": phrases})


def sung(text: str, **settings) -> tuple[np.ndarray, GroundTruth]:
    """A clean hymn sung through the synthesiser: its samples and its truth. Any default can be overridden."""
    values = dict(seed=1, sample_rate_hz=16000, hop_s=0.01, half_note_s=0.25, step_cents=150.0,
                  base_hz=130.0, slope_s=0.08) | settings
    section = SynthSection(first_phrase=0, half_note_s=values.pop("half_note_s"),
                           step_cents=values.pop("step_cents"))
    out = synthesise(string_of(text), SynthSettings(sections=(section,), **values))
    return out.samples, out.truth
