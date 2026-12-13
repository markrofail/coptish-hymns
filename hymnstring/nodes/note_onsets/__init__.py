"""Note onsets: where notes and breaths start inside each syllable."""

from hymnstring.audio import AudioError, load
from hymnstring.contracts import NoteStarts, OnsetsInput
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.note_onsets import config
from hymnstring.nodes.note_onsets.detect import note_starts
from hymnstring.nodes.note_onsets.features import band_energy_db

_SLACK_S = 0.5  # how far the track may differ from the voice, or the syllables run past the track


def run(given: OnsetsInput) -> NoteStarts:
    track = given.pitch_track
    try:
        samples = load(given.voice.path, config.RATE_HZ)
    except AudioError as error:
        raise ContractError(f"note_onsets: {error}") from error
    span = len(track.f0_hz) * track.hop_s
    lasts = len(samples) / config.RATE_HZ
    if abs(span - lasts) > _SLACK_S:
        raise ContractError(f"note_onsets: the pitch track covers {span:.2f} s but the voice lasts {lasts:.2f} s")
    syllables = given.syllable_times.syllables
    if syllables and syllables[-1].end_s > span + _SLACK_S:
        raise ContractError(f"note_onsets: the syllable times run to {syllables[-1].end_s:.2f} s "
                            f"but the pitch track covers {span:.2f} s")
    energy = band_energy_db(samples, len(track.f0_hz), track.hop_s)
    return note_starts(track, energy, given.syllable_times)


NODE = Node("note_onsets", OnsetsInput, NoteStarts, run)
