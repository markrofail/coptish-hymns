"""Helpers for the Slice B tests: a short hymn, and stand-ins for the slow audio nodes."""

from hymnstring.contracts import HymnString, SynthSettings
from hymnstring.contracts.synth import SynthSection
from hymnstring.harness import Node
from hymnstring.nodes import lyric_aligner, note_onsets, pitch_contour, pulse_unit, step_size
from hymnstring.nodes.lyric_aligner import align
from hymnstring.synth import true_values


def hymn_of(*lines: str) -> HymnString:
    phrases = []
    for line in lines:
        head, notation = line.split(": ", 1)
        phrase_id, direction = head.split()
        phrases.append({"phrase_id": phrase_id, "direction": direction, "notation": notation})
    return HymnString.model_validate({"format_version": 1, "phrases": phrases})


def short_hymn() -> tuple[HymnString, SynthSettings]:
    """Two phrases, each opening on a syllable, with one silent and one added letter; one section."""
    string = hymn_of("p1 ltr: ⲁ:2 ^ ⲧ<+ⲉ>ⲛ:1 1", "p2 ltr: v <-ϩ>ⲁ:2 .1 ⲉ:2")
    section = SynthSection(first_phrase=0, half_note_s=0.3, step_cents=150.0)
    return string, SynthSettings(seed=0, sections=(section,), hop_s=0.01, sample_rate_hz=16000)


def stub_audio_nodes(monkeypatch, string: HymnString, settings: SynthSettings) -> dict[str, int]:
    """Replaces the pitch, onset, pulse, step and aligner nodes with ones that return the true values. Returns
    the live count of calls per node name."""
    truth = true_values(string, settings)
    calls = {"pitch_contour": 0, "note_onsets": 0, "pulse_unit": 0, "step_size": 0, "lyric_aligner": 0}

    def counted(module, answer):
        old = module.NODE

        def run(given):
            calls[old.name] += 1
            return answer(given)

        monkeypatch.setattr(module, "NODE", Node(old.name, old.input, old.output, run))

    counted(pitch_contour, lambda given: truth.pitch_track)
    counted(note_onsets, lambda given: truth.note_starts)
    counted(pulse_unit, lambda given: truth.pulse_unit)
    counted(step_size, lambda given: truth.step_size)
    counted(lyric_aligner, lambda given: align.split(given.voice.duration_s, len(given.sounds.syllables)))
    return calls
