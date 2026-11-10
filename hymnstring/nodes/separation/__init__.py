"""Separation: isolates the voice, or passes the full mix through when bypassed."""

from pathlib import Path

from hymnstring.audio import AudioError, decoded_duration, probe
from hymnstring.contracts import SeparationInput, Voice
from hymnstring.harness import ContractError, Node


def run(given: SeparationInput) -> Voice:
    if given.backend != "bypass":
        raise ContractError(f"separation: the {given.backend} backend isn't built in version 1; use bypass")
    try:
        path = Path(given.recording.path)
        info = probe(path)
        duration_s = decoded_duration(path)
    except AudioError as error:
        raise ContractError(f"separation: {error}") from error
    return Voice(
        path=given.recording.path,
        sample_rate_hz=info.sample_rate_hz,
        duration_s=duration_s,
        backend="bypass",
        accompaniment_path=None,
    )


NODE = Node("separation", SeparationInput, Voice, run)
