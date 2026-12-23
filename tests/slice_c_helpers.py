"""Helpers for the Slice C tests: the Slice A fixture text, a recorded store, a tiny WAV and stand-ins for the slow
audio nodes. Separation stays real."""

import json
import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import HymnString, HymnText, PreparedText, Sounds, SyllableTimes, SynthSettings
from hymnstring.contracts.base import TimeSpan
from hymnstring.contracts.synth import SynthSection
from hymnstring.harness import Node
from hymnstring.llm import Recorder
from hymnstring.nodes import lyric_aligner, note_onsets, pitch_contour, pulse_unit, step_size
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_form
from hymnstring.pronounce import pronounce
from hymnstring.synth import true_values
from hymnstring.text import prepare

from tests import pronounce_helpers

ROOT = Path(__file__).parent.parent
SETTINGS = SynthSettings(seed=8200, sections=(SynthSection(first_phrase=0, half_note_s=0.3, step_cents=150.0),),
                         hop_s=0.01, sample_rate_hz=16000)


def fixture_text() -> HymnText:
    return HymnText.model_validate_json((ROOT / "fixtures/slice_a/hymn_text.json").read_text(encoding="utf-8"))


def recorded_store(tmp: Path, prepared: PreparedText) -> Path:
    """A store holding a recorded answer (no corrections) for every pronunciation request of the text."""
    store = Path(tmp) / "llm"
    pronounce_helpers.record(store, {}, prepared)
    return store


def phrase_notation(prepared: PreparedText, sounds: Sounds, k: int, *, up: str = "^", down: str = "v") -> str:
    """Line k as one note of length 2 per syllable, the moves alternating `up` and `down`."""
    line = prepared.lines[k]
    tokens = []
    for n, index in enumerate(range(line.first_syllable, line.last_syllable + 1)):
        if n:
            tokens.append(up if n % 2 else down)
        tokens.append(f"{lyric_form(prepared.syllables[index].text, sounds.syllables[index])}:2")
    return " ".join(tokens)


def fixture_string(prepared: PreparedText, sounds: Sounds) -> HymnString:
    """One phrase per text line, one note of length 2 per syllable, moves alternating `^` and `v`."""
    return HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": f"p{k + 1}", "direction": "ltr", "notation": phrase_notation(prepared, sounds, k)}
        for k in range(len(prepared.lines))]})


def truth_seconds(string: HymnString) -> float:
    """How long the string lasts when sung with SETTINGS: the true pitch track's length."""
    track = true_values(string, SETTINGS).pitch_track
    return len(track.f0_hz) * track.hop_s


def tiny_wav(path: Path, seconds: float, hz: float = 220.0) -> Path:
    """A sine at `hz` (220 Hz by default), 16 kHz mono 16-bit, written with `wave`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rate = 16000
    frames = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * hz * i / rate)))
                      for i in range(int(round(seconds * rate))))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(frames)
    return path


def stub_audio_nodes(monkeypatch, string: HymnString, *, catch_all=()) -> dict[str, int]:
    """Replaces the pitch, aligner, onset, pulse and step nodes with ones that return the string's true values under
    SETTINGS; the aligner adds `catch_all` (pairs of seconds). Returns the live count of calls per node name."""
    truth = true_values(string, SETTINGS)
    spans = tuple(TimeSpan(start_s=start, end_s=end) for start, end in catch_all)
    times = SyllableTimes(syllables=truth.syllable_times.syllables,
                          catch_all=tuple(sorted((*truth.syllable_times.catch_all, *spans),
                                                 key=lambda s: s.start_s)))
    calls = {"pitch_contour": 0, "lyric_aligner": 0, "note_onsets": 0, "pulse_unit": 0, "step_size": 0}

    def counted(module, answer):
        old = module.NODE

        def run(given):
            calls[old.name] += 1
            return answer

        monkeypatch.setattr(module, "NODE", Node(old.name, old.input, old.output, run))

    counted(pitch_contour, truth.pitch_track)
    counted(lyric_aligner, times)
    counted(note_onsets, truth.note_starts)
    counted(pulse_unit, truth.pulse_unit)
    counted(step_size, truth.step_size)
    return calls


def stage_files(folder: Path) -> list[str]:
    """The names of the stage files (`*.in.json`, `*.out.json`, `*.code.txt`) in `folder`, sorted."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir()
                  if p.name.endswith((".in.json", ".out.json", ".code.txt")))


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass
class Case:
    hymn: HymnText
    prepared: PreparedText
    sounds: Sounds
    string: HymnString
    store: Path
    wav: Path
    seconds: float
    text_path: Path
    out: Path
    calls: dict


def make_case(monkeypatch, tmp_path, *, catch_all=None) -> Case:
    """The fixture text with a recorded store, its string's true audio values from stubbed nodes, and a tiny WAV
    as long as the string plus a second. `catch_all(string, seconds)` gives extra aligner spans."""
    hymn = fixture_text()
    prepared = prepare(hymn)
    store = recorded_store(tmp_path, prepared)
    sounds = pronounce(prepared, Recorder(store, mode="replay"))
    string = fixture_string(prepared, sounds)
    seconds = truth_seconds(string) + 1.0
    if catch_all is not None:
        catch_all = catch_all(string, seconds)
    calls = stub_audio_nodes(monkeypatch, string, catch_all=catch_all or ())
    wav = tiny_wav(tmp_path / "hymn.wav", seconds)
    text_path = tmp_path / "hymn_text.json"
    text_path.write_text(hymn.model_dump_json(), encoding="utf-8")
    return Case(hymn, prepared, sounds, string, store, wav, seconds, text_path, tmp_path / "out", calls)


def cli(case: Case, *more: str) -> list[str]:
    """The command's arguments for the case; a later `--store` or `--out` in `more` wins."""
    return ["--audio", str(case.wav), "--text", str(case.text_path), "--out", str(case.out),
            "--store", str(case.store), *more]
