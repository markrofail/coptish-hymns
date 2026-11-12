"""Syllable times from the forced-alignment path.

Conventions:
- Every time is a frame index times the frame length, so a syllable's end and the next syllable's start
  come from one integer and are equal.
- A frame's time is the start of the frame.
- The text is framed by a star at each end and has none inside, because `AlignerInput` carries no line
  breaks. The stars soak up the audio before and after the hymn, and that audio becomes `catch_all`.
- A syllable starts at the first frame of its first letter and ends where the next syllable starts, or at
  the closing star. A held vowel and the blanks after it belong to the syllable.

Known limit: the closing star costs nothing per frame, so the best path starts it right after the last
letter's frame. A last syllable that ends in a held vowel therefore loses that vowel to `catch_all`. When
the frames inside the text are costly, both stars can pull text audio into `catch_all`. `note_onsets` must
not rely on the last syllable's end until the owner decides how to treat it.
"""
from __future__ import annotations

import numpy as np

from hymnstring.audio import AudioError, load
from hymnstring.contracts import AlignerInput, SyllableTimes
from hymnstring.contracts.audio import SyllableTime
from hymnstring.contracts.base import TimeSpan
from hymnstring.contracts.text import Sounds
from hymnstring.harness import ContractError
from hymnstring.models import ModelError
from hymnstring.nodes.lyric_aligner import config, mms
from hymnstring.nodes.lyric_aligner.ctc import AlignError, cells_needed, force_align, frames_needed

OUTSIDE = -1  # the owner of a star


def targets_for(sounds: Sounds) -> tuple[list[int], list[int]]:
    """The star, each syllable's letters as `LABELS` indices, then the star; and who owns each token."""
    targets, owners = [mms.STAR], [OUTSIDE]
    for syllable in sounds.syllables:
        if not syllable.romanised:
            raise AlignError(f"syllable {syllable.syllable_index} has no letters to align")
        for letter in syllable.romanised:
            index = mms.LABELS.find(letter)
            if index < 1:
                raise AlignError(f"syllable {syllable.syllable_index}: the model has no letter {letter!r}")
            targets.append(index)
            owners.append(syllable.syllable_index)
    return [*targets, mms.STAR], [*owners, OUTSIDE]


def times_from_path(
    path: np.ndarray, targets: list[int], owners: list[int], log_probs: np.ndarray, frame_s: float
) -> SyllableTimes:
    """Read each syllable's span, confidence and the stars' spans off a path from `force_align`."""
    path = np.asarray(path)
    total = len(path)
    emitted = [t for t in range(total) if path[t] >= 0]
    owner_at = {t: owners[int(path[t])] for t in emitted}

    first: dict[int, int] = {}
    end: dict[int, int] = {}
    score: dict[int, list[float]] = {}
    # One pass backwards, carrying the nearest later emitted frame whose owner differs from this one's.
    other_after: dict[int, int] = {}
    carried, last_t = total, None
    for t in reversed(emitted):
        if last_t is not None and owner_at[t] != owner_at[last_t]:
            carried = last_t
        other_after[t] = carried
        last_t = t
    for t in emitted:
        owner = owner_at[t]
        if owner == OUTSIDE:
            continue
        if owner not in first:
            first[owner] = t
        end[owner] = other_after[t]
        score.setdefault(owner, []).append(float(np.exp(log_probs[t, targets[int(path[t])]])))

    syllables = tuple(
        SyllableTime(
            syllable_index=owner,
            start_s=first[owner] * frame_s,
            end_s=end[owner] * frame_s,
            confidence=min(1.0, max(0.0, float(np.mean(score[owner])))),
        )
        for owner in sorted(first)
    )

    catch_all, begin = [], None
    for t in range(total + 1):
        star = t < total and path[t] >= 0 and owner_at[t] == OUTSIDE
        if star and begin is None:
            begin = t
        if not star and begin is not None:
            catch_all.append(TimeSpan(start_s=begin * frame_s, end_s=t * frame_s))
            begin = None
    return SyllableTimes(syllables=syllables, catch_all=tuple(catch_all))


def split(duration_s: float, count: int) -> SyllableTimes:
    """The lighter fallback: the recording cut into equal parts."""
    return SyllableTimes(
        syllables=tuple(
            SyllableTime(
                syllable_index=i,
                start_s=i * duration_s / count,
                end_s=(i + 1) * duration_s / count,
                confidence=0.0,
            )
            for i in range(count)
        ),
        catch_all=(),
    )


def _align(given: AlignerInput) -> SyllableTimes:
    samples = load(given.voice.path, config.RATE_HZ)
    targets, owners = targets_for(given.sounds)
    needed = frames_needed(targets)
    if mms.frames(len(samples)) < needed:
        seconds = (config.FIRST_FRAME + config.HOP * (needed - 1)) / config.RATE_HZ
        raise AlignError(
            f"the text needs at least {seconds:.2f} s of audio; the recording has {len(samples) / config.RATE_HZ:.2f} s"
        )
    frames = mms.frames(len(samples))
    cells = cells_needed(frames, targets)
    if cells > config.MAX_CELLS:
        raise AlignError(
            f"the recording ({len(samples) / config.RATE_HZ / 60:.1f} min) and text ({len(targets)} tokens) need "
            f"{cells:,} aligner cells, over MAX_CELLS = {config.MAX_CELLS:,} in hymnstring/nodes/lyric_aligner/config.py"
        )
    log_probs = mms.emissions(samples)
    path = force_align(log_probs, targets, max_cells=config.MAX_CELLS)
    return times_from_path(path, targets, owners, log_probs, mms.FRAME_S)


def run(given: AlignerInput) -> SyllableTimes:
    count = len(given.sounds.syllables)
    if count == 0:
        raise ContractError("lyric_aligner: nothing to align")
    backend = config.BACKEND
    if backend == "split":
        return split(given.voice.duration_s, count)
    if backend != "mms":
        raise ContractError(f"lyric_aligner: the {backend} backend isn't built; use mms or split")
    try:
        return _align(given)
    except (AudioError, ModelError, AlignError) as error:
        raise ContractError(f"lyric_aligner: {error}") from error
