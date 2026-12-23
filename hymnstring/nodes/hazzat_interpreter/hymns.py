"""The synthetic hymns the interpreter is developed and scored on, their sounds, and cached node inputs.

A hymn is four phrases, each one text line (a syllable starts every phrase), sung with one tempo and step
section. Seeds 4000-4049 are the dev range, 4100-4149 the held-out range. Seeds 5200-5299 are a second dev range:
the first onset fix's held-out run, spent since, and used with the first to measure upstream node fixes. Seeds
5600-5699 are a check range, never tuned on: kept for a check of the stacked code with Claude. The audio chain is
slow, so what the pitch, onset, pulse, step and miner nodes find is cached as JSON under
`work/interp-eval-cache/plain/<seed>.json` (delete it when an audio node changes).
"""

import hashlib
import json
import random
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from hymnstring.contracts import (
    GroundTruth,
    HymnString,
    InterpreterInput,
    MinerInput,
    NoteStarts,
    OnsetsInput,
    PitchTrack,
    PreparedText,
    PulseInput,
    PulseUnit,
    StepInput,
    StepSize,
    Sounds,
    SynthSettings,
    Voice,
)
from hymnstring.contracts.judgement import Patterns
from hymnstring.contracts.text import LetterFlag, SyllableSound
from hymnstring.contracts.synth import SynthSection
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_flags
from hymnstring.nodes.note_onsets import run as onsets_run
from hymnstring.nodes.pattern_miner import run as miner_run
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.nodes.pulse_unit import run as pulse_run
from hymnstring.nodes.pulse_unit.evaluate import WOBBLES, synthetic_text
from hymnstring.nodes.step_size import run as step_run
from hymnstring.nodes.step_size.evaluate import DRIFTS
from hymnstring.notation import FlatNote, Syllable, parse_hymn, walk_chains
from hymnstring.pronounce.letters import romanise, word_sounds
from hymnstring.slice_a.run import work_dir
from hymnstring.synth import random_hymn, random_settings, synthesise, true_values, write_wav

PHRASES = 4
DEV = range(4000, 4050)
DEV2 = range(5200, 5300)  # a second dev range, spent as the first onset fix's held-out
CHECK = range(5600, 5700)  # a check range, not tuned on: kept for a check of the stacked code with Claude
HELD_OUT = range(4100, 4150)
DEFAULT_CACHE = work_dir() / "interp-eval-cache"
# bump by hand when the audio chain (a node, or `_sing_and_hear`) changes what it finds. 5: the onset node's soft
# syllable start (2026-12-23); its syllable times are exact here, so only the cue-free starts could differ
CACHE_VERSION = 5


def interpreter_hymn(seed: int) -> tuple[HymnString, SynthSettings]:
    """The seed's four-phrase hymn, and the settings it is sung with (one section)."""
    string = random_hymn(seed, phrases=PHRASES, syllable_per_phrase=True).string
    rng = random.Random(seed + 2_000_000)
    section = SynthSection(first_phrase=0, half_note_s=rng.uniform(0.15, 0.5), step_cents=rng.uniform(80, 240))
    heard = conditions(seed)
    settings = random_settings(seed, PHRASES).model_copy(update={
        "sections": (section,),
        "sample_rate_hz": heard.sample_rate_hz,
        "noise_snr_db": heard.noise_snr_db,
        "echo_rt60_s": heard.echo_rt60_s,
        "timing_wobble": WOBBLES[(seed // 8) % 4],
        "drift_cents_per_min": DRIFTS[(seed // 16) % 5],
    })
    return string, settings


def synthetic_sounds(string: HymnString, text: PreparedText) -> Sounds:
    """What the pronunciation node would say of the synthetic text, with the true string's silent and added letters."""
    written = [
        event.lyric
        for chained in walk_chains(parse_hymn(string.text))
        for event in chained.flat.events
        if isinstance(event, FlatNote) and isinstance(event.lyric, Syllable)
    ]
    if len(written) != len(text.syllables):
        raise ValueError(f"the string writes {len(written)} syllables but the text has {len(text.syllables)} syllables")
    syllables = []
    for i, syllable in enumerate(text.syllables):
        sounds = word_sounds((syllable.text,), (False,))[0] or ("a",)
        _, silent, added = lyric_flags(written[i])
        syllables.append(SyllableSound(
            syllable_index=i, sounds=tuple(sounds), romanised=romanise(tuple(sounds)),
            silent=tuple(LetterFlag(position=p, letter=ch) for p, ch in silent),
            added=tuple(LetterFlag(position=p, letter=ch) for p, ch in added),
        ))
    return Sounds(tradition=text.tradition, syllables=tuple(syllables))


@dataclass(frozen=True)
class Heard:
    """What the audio chain measured, and the patterns the miner found with the node pulse and with the true one."""

    track: PitchTrack
    notes: NoteStarts
    pulse: PulseUnit
    step: StepSize
    patterns_node: Patterns
    patterns_true: Patterns


_PARTS = (("track", PitchTrack), ("notes", NoteStarts), ("pulse", PulseUnit), ("step", StepSize),
          ("patterns_node", Patterns), ("patterns_true", Patterns))


def _sing_and_hear(seed: int) -> Heard:
    """Sings the seed's hymn and runs the pitch, onset, pulse, step and miner nodes on it."""
    string, settings = interpreter_hymn(seed)
    sung = synthesise(string, settings)
    text = synthetic_text(string, settings)
    times = sung.truth.syllable_times
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / f"hymn{seed}.wav"
        write_wav(wav, sung.samples, sung.sample_rate_hz)
        voice = Voice(path=str(wav), sample_rate_hz=sung.sample_rate_hz,
                      duration_s=len(sung.samples) / sung.sample_rate_hz, backend="bypass", accompaniment_path=None)
        track = pitch_run(voice)
        notes = onsets_run(OnsetsInput(voice=voice, pitch_track=track, syllable_times=times))
    pulse = pulse_run(PulseInput(voice=voice, text=text, syllable_times=times, note_starts=notes))
    step = step_run(StepInput(pitch_track=track, note_starts=notes, pulse_unit=pulse))
    truth = sung.truth

    def mine(unit: PulseUnit) -> Patterns:
        return miner_run(MinerInput(text=text, pitch_track=track, pulse_unit=unit, note_starts=notes,
                                    syllable_times=times, library=None))

    return Heard(track, notes, pulse, step, mine(pulse), mine(truth.pulse_unit))


def heard(seed: int, cache: Path) -> Heard:
    """The seed's measurements, from the cache or, on a miss, from singing and hearing the hymn.

    The cache file holds a fingerprint of the hymn's text, its settings and `CACHE_VERSION`; a file with another
    fingerprint is a miss and is overwritten. A change to the audio-node code is not seen by the fingerprint:
    bump `CACHE_VERSION` or delete the cache."""
    string, settings = interpreter_hymn(seed)
    fingerprint = hashlib.sha256(
        f"{CACHE_VERSION}\n{string.text}\n{settings.model_dump_json()}".encode()).hexdigest()
    path = cache / "plain" / f"{seed}.json"
    if path.exists():
        parts = json.loads(path.read_text())
        if parts.get("fingerprint") == fingerprint:
            return Heard(*(model.model_validate(parts[name]) for name, model in _PARTS))
    found = _sing_and_hear(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"fingerprint": fingerprint,
                                     **{name: getattr(found, name).model_dump(mode="json") for name, _ in _PARTS}}))
    temporary.rename(path)
    return found


@dataclass(frozen=True)
class Case:
    seed: int
    string: HymnString
    settings: SynthSettings
    truth: GroundTruth
    data: InterpreterInput


def case(seed: int, inputs: Literal["node", "true"], cache: Path) -> Case:
    """One hymn with the interpreter's input. Syllable times are always true; the step and pulse are the nodes'
    (`node`) or the truth (`true`)."""
    if not any(seed in seeds for seeds in (DEV, DEV2, CHECK, HELD_OUT)):
        raise ValueError(f"seed {seed} is not a dev seed (4000-4049, 5200-5299), a check seed (5600-5699) or a "
                         "held-out seed (4100-4149)")
    string, settings = interpreter_hymn(seed)
    truth = true_values(string, settings)
    text = synthetic_text(string, settings)
    found = heard(seed, cache)
    node = inputs == "node"
    data = InterpreterInput(
        text=text, sounds=synthetic_sounds(string, text), pitch_track=found.track,
        pulse_unit=found.pulse if node else truth.pulse_unit,
        step_size=found.step if node else truth.step_size,
        note_starts=found.notes, syllable_times=truth.syllable_times,
        patterns=found.patterns_node if node else found.patterns_true,
        library=None, last_try=None, last_report=None,
    )
    return Case(seed, string, settings, truth, data)
