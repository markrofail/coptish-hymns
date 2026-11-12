"""Pitch contour: pitch every 10 ms, plus vibrato."""

import numpy as np

from hymnstring.audio import AudioError, load
from hymnstring.contracts import PitchTrack, Voice
from hymnstring.harness import ContractError, Node
from hymnstring.models import ModelError
from hymnstring.nodes.pitch_contour import config
from hymnstring.nodes.pitch_contour.rmvpe import track
from hymnstring.nodes.pitch_contour.vibrato import find_vibrato

HOP_S = config.HOP / config.RATE_HZ  # 0.01


def run(voice: Voice) -> PitchTrack:
    if config.BACKEND != "rmvpe":
        raise ContractError(f"pitch_contour: the {config.BACKEND} backend isn't built in version 1; use rmvpe")
    try:
        samples = load(voice.path, config.RATE_HZ)
        f0, confidence = track(samples)
    except (AudioError, ModelError) as error:
        raise ContractError(f"pitch_contour: {error}") from error
    return PitchTrack(
        hop_s=HOP_S,
        f0_hz=tuple(None if np.isnan(f) else float(f) for f in f0),
        confidence=tuple(float(c) for c in confidence),
        vibrato=find_vibrato(f0, HOP_S),
    )


NODE = Node("pitch_contour", Voice, PitchTrack, run)
