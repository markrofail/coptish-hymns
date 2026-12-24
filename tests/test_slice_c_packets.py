"""Slice C stand-in pictures and the reading packet (D9): what a blind reader is given, and that it holds nothing
from the chain."""

import hashlib
import json
import re
import shutil
from pathlib import Path

import numpy as np
import pytest

from hymnstring.contracts import PitchTrack
from hymnstring.slice_c.chain import hear
from hymnstring.slice_c.standin import __main__ as standin_cli
from hymnstring.slice_c.standin import pictures
from hymnstring.slice_c.standin.packets import build_reading_packet, phrase_spans
from hymnstring.slice_c.standin.pictures import PictureError, render_phrase_svg, to_png
from hymnstring.slice_c.standin.readings import STAND_IN

from tests.slice_c_helpers import Case, make_case, read_json

PROTOCOL = Path(pictures.__file__).parent
SENTINELS = ("7.777", "8.888", "0.4321", "987.6", ":13", "SENTINEL")


@pytest.fixture
def case(monkeypatch, tmp_path) -> Case:
    return make_case(monkeypatch, tmp_path)


def reference(case: Case, path: Path) -> list[float]:
    n = len(case.prepared.syllables)
    taps = [round(0.5 + 0.4 * i, 3) for i in range(n)]
    path.write_text(json.dumps({"fingerprint": case.prepared.fingerprint, "syllables": n, "taps": taps}),
                    encoding="utf-8")
    return taps


def overwrite_with_sentinels(folder: Path) -> None:
    (folder / "lyric_aligner.out.json").write_text(json.dumps({"start": 7.777}), encoding="utf-8")
    (folder / "note_onsets.out.json").write_text(json.dumps({"start": 8.888}), encoding="utf-8")
    (folder / "pulse_unit.out.json").write_text(json.dumps({"half": 0.4321}), encoding="utf-8")
    (folder / "step_size.out.json").write_text(json.dumps({"step": 987.6}), encoding="utf-8")
    (folder / "hazzat_interpreter.out.json").write_text(json.dumps({"notation": "x:13"}), encoding="utf-8")
    (folder / "page.html").write_text("<p>SENTINEL</p>", encoding="utf-8")


def test_the_reading_packet_holds_no_chain_output(case, tmp_path):
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    overwrite_with_sentinels(heard.folder)
    ref = tmp_path / "ref.json"
    taps = reference(case, ref)
    out = tmp_path / "packet"
    assert standin_cli.main(["packet", "--run", str(heard.folder), "--reference", str(ref), "--out", str(out),
                             "--no-png"]) == 0
    files = sorted(p.name for p in out.iterdir())
    assert {"phrase-p1.svg", "phrase-p2.svg", "syllables.json", "phrases.json", "READER.md",
            "manifest.json"} <= set(files)
    for path in out.iterdir():
        body = path.read_text(encoding="utf-8")
        for sentinel in SENTINELS:
            assert sentinel not in body, (path.name, sentinel)
    manifest = read_json(out / "manifest.json")
    assert manifest["label"] == STAND_IN
    assert sorted(manifest["files"]) == [f for f in files if f != "manifest.json"]
    for name, digest in manifest["files"].items():
        assert digest == hashlib.sha256((out / name).read_bytes()).hexdigest()
    assert "aligner" in manifest["excludes"] and "page" in manifest["excludes"]
    syllables = read_json(out / "syllables.json")
    assert [s["index"] for s in syllables] == list(range(len(case.prepared.syllables)))
    assert [s["start_s"] for s in syllables] == taps
    assert set(syllables[0]) == {"index", "text", "sounds", "romanised", "word_start", "line", "phrase_id",
                                 "start_s"}
    assert syllables[0]["word_start"] is True and syllables[0]["phrase_id"] == "p1"
    phrases = read_json(out / "phrases.json")
    assert [p["phrase_id"] for p in phrases] == ["p1", "p2"]
    assert set(phrases[0]) == {"phrase_id", "start_s", "end_s", "first_syllable", "last_syllable"}


def test_phrase_spans_follow_the_reference_starts(case):
    text = case.prepared
    starts = [10.0 + 2.0 * i for i in range(len(text.syllables))]
    spans = phrase_spans(text, starts, 1000.0)
    first = [starts[line.first_syllable] for line in text.lines]
    last = starts[text.lines[-1].last_syllable]
    assert spans[0] == ("p1", pytest.approx(first[0] - 0.3), pytest.approx(first[1] + 0.3))
    assert spans[-1] == (f"p{len(text.lines)}", pytest.approx(first[-1] - 0.3), pytest.approx(last + 4.0))
    short = phrase_spans(text, starts, last + 1.0)
    assert short[-1][2] == pytest.approx(last + 1.0)
    assert phrase_spans(text, [s - 9.9 for s in starts], 1000.0)[0][1] == 0.0


def synthetic(seconds: float = 3.0, rate: int = 16000):
    t = np.arange(int(seconds * rate)) / rate
    samples = (0.4 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    frames = int(seconds / 0.01)
    f0 = tuple(None if 100 <= i < 120 else 220.0 * 2 ** ((i % 50) / 600) for i in range(frames))
    return samples, rate, PitchTrack(hop_s=0.01, f0_hz=f0, confidence=(0.9,) * frames, vibrato=())


def test_the_picture_marks_every_syllable_and_names_no_pitch():
    samples, rate, track = synthetic()
    marks = [(0.5, "0 ab"), (1.0, "1 cd"), (1.7, "2 ef"), (2.6, "3 gh")]
    svg = render_phrase_svg(samples, rate, track, 0.2, 2.0, marks)
    bare = re.sub(r'href="data:[^"]*"', 'href=""', svg)
    for label in ("0 ab", "1 cd", "2 ef"):
        assert bare.count(f">{label}<") == 1
    assert "3 gh" not in bare
    assert "cents" in bare and "time in seconds" in bare
    assert re.search(r">1\.0<", bare) and re.search(r">0\.5<", bare)
    assert not re.search(r"\b[A-G][#b]?\d\b", bare)
    assert "bpm" not in bare.lower() and "semitone" not in bare.lower()
    assert "unvoiced" in bare


def test_to_png_needs_rsvg(tmp_path, monkeypatch):
    svg = tmp_path / "a.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20"/></svg>',
                   encoding="utf-8")
    real = shutil.which("rsvg-convert")
    monkeypatch.setattr(pictures.shutil, "which", lambda name: None)
    with pytest.raises(PictureError, match="brew install librsvg"):
        to_png(svg, tmp_path / "a.png")
    monkeypatch.undo()
    if real is None:
        pytest.skip("rsvg-convert is not installed")
    to_png(svg, tmp_path / "a.png")
    assert (tmp_path / "a.png").read_bytes().startswith(b"\x89PNG")


def test_the_protocol_is_frozen_and_labelled(case, tmp_path):
    reader = (PROTOCOL / "READER.md").read_text(encoding="utf-8")
    adjudicator = (PROTOCOL / "ADJUDICATOR.md").read_text(encoding="utf-8")
    assert "stand-in, not a cantor" in reader and "stand-in, not a cantor" in adjudicator
    for key in ("reader", "verses", "half_note_s", "step_cents", "phrases", "events", "start_s", "kind", "syllable",
                "level", "length", "abrupt", "group", "groups"):
        assert f'"{key}"' in reader, key
    assert "ignored" in reader and "summed" in reader
    assert "proposals.json" in adjudicator and "own" in adjudicator and "none" in adjudicator
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    ref = tmp_path / "ref.json"
    reference(case, ref)
    out = tmp_path / "packet"
    assert standin_cli.main(["packet", "--run", str(heard.folder), "--reference", str(ref), "--out", str(out),
                             "--no-png"]) == 0
    manifest = read_json(out / "manifest.json")
    assert manifest["protocol_sha256"] == hashlib.sha256((PROTOCOL / "READER.md").read_bytes()).hexdigest()
    assert (out / "READER.md").read_bytes() == (PROTOCOL / "READER.md").read_bytes()


def test_the_packet_builder_refuses_a_line_with_no_start(case, tmp_path):
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    taps = [None] * len(case.prepared.syllables)
    with pytest.raises(PictureError, match="p1"):
        build_reading_packet(case.wav, case.prepared, case.sounds, synthetic()[2], taps, tmp_path / "x", png=False)
    assert heard
