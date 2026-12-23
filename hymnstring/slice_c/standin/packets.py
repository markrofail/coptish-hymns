"""The reading packet for the blind stand-in readers (D9): one picture per phrase, the syllable list, the frozen
READER.md and a manifest of hashes. Nothing here reads a stage file other than the four the command names, so no
output of the aligner, onsets, pulse, step, miner, interpreter, round trip or page can reach a reader."""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from hymnstring.audio import load
from hymnstring.contracts import PitchTrack, PreparedText, Sounds
from hymnstring.slice_b.stages import write_json
from hymnstring.slice_c.standin.pictures import PictureError, render_phrase_svg, to_png
from hymnstring.slice_c.standin.readings import STAND_IN

READER = Path(__file__).with_name("READER.md")
RATE_HZ = 16000
BEFORE_S, AFTER_S, LAST_TAIL_S = 0.3, 0.3, 4.0
EXCLUDES = "no output of the aligner, onsets, pulse, step, miner, interpreter, round trip or page"


def protocol_sha256() -> str:
    return hashlib.sha256(READER.read_bytes()).hexdigest()


def _line_starts(text: PreparedText, starts: Sequence[float | None], k: int) -> list[float]:
    line = text.lines[k]
    found = [s for s in starts[line.first_syllable:line.last_syllable + 1] if s is not None]
    if not found:
        raise PictureError(f"p{k + 1}: the reference has no start for any syllable of this line")
    return found


def phrase_spans(text: PreparedText, starts: Sequence[float | None], duration_s: float
                 ) -> tuple[tuple[str, float, float], ...]:
    """(id, start, end) for each line: from its first start less 0.3 s to the next line's first start plus 0.3 s.
    The last line ends at its last start plus 4 s, or at the end of the recording."""
    spans = []
    for k in range(len(text.lines)):
        mine = _line_starts(text, starts, k)
        begin = max(mine[0] - BEFORE_S, 0.0)
        if k + 1 < len(text.lines):
            end = _line_starts(text, starts, k + 1)[0] + AFTER_S
        else:
            end = min(duration_s, mine[-1] + LAST_TAIL_S)
        spans.append((f"p{k + 1}", begin, end))
    return tuple(spans)


def build_reading_packet(audio: Path, text: PreparedText, sounds: Sounds, track: PitchTrack,
                         starts: Sequence[float | None], out: Path, *, png: bool = True) -> Path:
    """Writes the packet into `out` and returns it."""
    if len(starts) != len(text.syllables):
        raise PictureError(f"the reference has {len(starts)} starts for {len(text.syllables)} syllables")
    samples = load(audio, RATE_HZ)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    spans = phrase_spans(text, starts, len(samples) / RATE_HZ)
    line_of = {i: line for line in text.lines for i in range(line.first_syllable, line.last_syllable + 1)}
    marks = [(s, f"{i} {sounds.syllables[i].romanised}") for i, s in enumerate(starts) if s is not None]
    names: list[str] = []
    phrases = []
    for (phrase_id, begin, end), line in zip(spans, text.lines):
        svg = out / f"phrase-{phrase_id}.svg"
        svg.write_text(render_phrase_svg(samples, RATE_HZ, track, begin, end, marks), encoding="utf-8")
        names.append(svg.name)
        if png:
            to_png(svg, svg.with_suffix(".png"))
            names.append(f"phrase-{phrase_id}.png")
        phrases.append({"phrase_id": phrase_id, "start_s": round(begin, 3), "end_s": round(end, 3),
                        "first_syllable": line.first_syllable, "last_syllable": line.last_syllable})
    rows = []
    for syllable in text.syllables:
        i = syllable.index
        line = line_of[i]
        previous = text.syllables[i - 1] if i else None
        rows.append({"index": i, "text": syllable.text, "sounds": list(sounds.syllables[i].sounds),
                     "romanised": sounds.syllables[i].romanised,
                     "word_start": previous is None or previous.word_index != syllable.word_index
                     or i == line.first_syllable,
                     "line": line.index, "phrase_id": f"p{line.index + 1}",
                     "start_s": None if starts[i] is None else round(float(starts[i]), 3)})
    write_json(out / "syllables.json", rows)
    write_json(out / "phrases.json", phrases)
    (out / "READER.md").write_bytes(READER.read_bytes())
    names += ["syllables.json", "phrases.json", "READER.md"]
    files = {name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in sorted(names)}
    write_json(out / "manifest.json", {"label": STAND_IN, "protocol_sha256": protocol_sha256(), "files": files,
                                       "excludes": EXCLUDES})
    return out


def packet_from_run(run: Path, reference: Path, out: Path, *, png: bool = True) -> Path:
    """The packet for a run folder, reading only its text, pronunciation, separation and pitch stage outputs."""
    from hymnstring.contracts import Voice
    from hymnstring.nodes.lyric_aligner.evaluate import read_taps

    run = Path(run)

    def stage(name: str):
        path = run / f"{name}.out.json"
        try:
            return path.read_text(encoding="utf-8")
        except OSError as error:
            raise PictureError(f"cannot read {path}: {error}") from None

    text = PreparedText.model_validate_json(stage("text_prep"))
    sounds = Sounds.model_validate_json(stage("pronunciation"))
    voice = Voice.model_validate_json(stage("separation"))
    track = PitchTrack.model_validate_json(stage("pitch_contour"))
    try:
        starts = read_taps(reference, text)
    except (OSError, ValueError) as error:
        raise PictureError(f"the reference {reference}: {error}") from None
    return build_reading_packet(Path(voice.path), text, sounds, track, starts, out, png=png)
