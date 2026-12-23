import hashlib

from hymnstring.contracts import SyllableTimes
from hymnstring.contracts.audio import SyllableTime
from hymnstring.nodes.lyric_aligner.evaluate import score_starts
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.nodes.pulse_unit.evaluate import WOBBLES, synthetic_text
from hymnstring.nodes.step_size.evaluate import DRIFTS
from hymnstring.notation import parse_hymn
from hymnstring.slice_b.hymns import (
    DEV, HELD_OUT, MIN_SYLLABLE_S, ONSET_DEV, ONSET_HELD_OUT, PHRASES, aligner_like, slice_b_hymn,
)
from hymnstring.synth import true_values
from hymnstring.synth.score import build_score

PINNED_SHA256 = "727531efb03b2ceaf6ef53a7a267f8c54bebe402ec3048b04be02103a79a250a"


def test_onset_ranges_are_8000_to_8199():
    assert ONSET_DEV == range(8000, 8100) and ONSET_HELD_OUT == range(8100, 8200)
    for r in (ONSET_DEV, ONSET_HELD_OUT):
        for other in (DEV, HELD_OUT, range(8200, 8300)):
            assert not set(r) & set(other)
    assert not set(ONSET_DEV) & set(ONSET_HELD_OUT)


def test_every_hymn_has_eight_lines_in_two_verses():
    for seed in DEV:
        string, settings = slice_b_hymn(seed)
        text = synthetic_text(string, settings)
        assert len(string.phrases) == PHRASES == len(text.lines) == 8
        assert [s.first_phrase for s in settings.sections] == [0, 4]
        assert text.lines[3].verse_index == 0
        assert text.lines[4].verse_index == 1
        build_score(parse_hymn(string.text), settings)
    for seed in HELD_OUT:
        string, settings = slice_b_hymn(seed)
        build_score(parse_hymn(string.text), settings)


def test_settings_follow_the_interpreter_conditions():
    _, settings = slice_b_hymn(7003)
    heard = conditions(7003)
    assert settings.noise_snr_db == heard.noise_snr_db
    assert settings.echo_rt60_s == heard.echo_rt60_s
    assert settings.sample_rate_hz == heard.sample_rate_hz
    assert settings.timing_wobble == WOBBLES[(7003 // 8) % 4]
    assert settings.drift_cents_per_min == DRIFTS[(7003 // 16) % 5]


def test_hymns_are_pinned():
    parts = []
    for seed in range(7000, 7010):
        string, settings = slice_b_hymn(seed)
        parts.append(string.text + settings.model_dump_json())
    assert hashlib.sha256("\n".join(parts).encode()).hexdigest() == PINNED_SHA256


def _truth(seed):
    truth = true_values(*slice_b_hymn(seed))
    return truth, truth.pitch_track.hop_s * len(truth.pitch_track.f0_hz)


def test_aligner_like_matches_the_aligner_error():
    """Pool the 100 recordings into one SyllableTimes (each laid after the last) and score it once with the
    evaluator's own score_starts."""
    pooled, taps, offset = [], [], 0.0
    for seed in range(7000, 7100):
        truth, duration = _truth(seed)
        got = aligner_like(truth.syllable_times, duration, seed)
        for g, t in zip(got.syllables, truth.syllable_times.syllables):
            pooled.append(SyllableTime(start_s=g.start_s + offset, end_s=g.end_s + offset,
                                       syllable_index=len(pooled), confidence=g.confidence))
            taps.append(t.start_s + offset)
        offset += duration
    score = score_starts(SyllableTimes(syllables=tuple(pooled), catch_all=()), taps)
    assert score.count == len(taps) > 1000
    assert 0.040 <= score.median_error_s <= 0.060
    assert score.within_250 >= 0.95


def test_aligner_like_is_a_valid_aligner_output():
    for seed in range(7000, 7020):
        truth, duration = _truth(seed)
        times = truth.syllable_times
        got = aligner_like(times, duration, seed)
        SyllableTimes.model_validate(got.model_dump())
        assert len(got.syllables) == len(times.syllables)
        for a, b in zip(got.syllables, got.syllables[1:]):
            assert b.start_s - a.start_s >= MIN_SYLLABLE_S - 1e-9
            assert a.end_s == b.start_s
        assert got.syllables[-1].end_s <= duration + 1e-9
        for span in got.catch_all:
            for s in got.syllables:
                assert span.end_s <= s.start_s + 1e-9 or span.start_s >= s.end_s - 1e-9
        assert [s.confidence for s in got.syllables] == [s.confidence for s in times.syllables]


def test_aligner_like_is_seeded():
    truth, duration = _truth(7000)
    times = truth.syllable_times
    assert aligner_like(times, duration, 7000) == aligner_like(times, duration, 7000)
    assert aligner_like(times, duration, 7000) != aligner_like(times, duration, 7001)


def test_aligner_like_stays_inside_the_recording():
    times = SyllableTimes(
        syllables=(SyllableTime(start_s=0.0, end_s=0.3, syllable_index=0, confidence=0.9),
                   SyllableTime(start_s=0.3, end_s=0.6, syllable_index=1, confidence=0.8),
                   SyllableTime(start_s=0.6, end_s=1.0, syllable_index=2, confidence=0.7)),
        catch_all=())
    for seed in range(200):
        got = aligner_like(times, 1.0, seed)
        SyllableTimes.model_validate(got.model_dump())
        assert got.syllables[0].start_s >= 0
        assert got.syllables[-1].end_s <= 1.0
