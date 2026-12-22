"""The planted test set: hymns with known repeats and look-alikes, checked free of chance repeats."""

import hashlib
import re
from dataclasses import replace

import pytest

from hymnstring.contracts import HymnString
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.planted import (
    GEN_AUDIO_EDITS,
    GEN_LENGTH_TOL,
    GEN_MIN_NEAR,
    GEN_MIN_NOTES,
    GEN_PITCH_TOL,
    GEN_SEEDED_EDITS,
    _Pat,
    background_chance,
    check,
    distractor_closeness,
    miner_input,
    planted_case,
)
from hymnstring.notation import parse_hymn
from hymnstring.synth import build_score
from tests.miner_helpers import dev_case, written

SEEDS = range(3000, 3040)
# re-pinned 2026-12-22 (controller ruling, Fix A): section boundaries moved to keep D13; hymns otherwise unchanged
FINGERPRINT = "8c05330b57b3600c51d2bdb0beb08b10f154fdc4a44fa46968594174a8108a96"
GEN_RATE, CONFIG_RATE, GEN_SHARE, CONFIG_SHARE = 100 / 220, 0.0, 0.5, 0.0


case = dev_case  # drawn once per session, shared with the evaluation tests


def test_same_seed_same_case():
    assert planted_case(3000) == planted_case(3000)


def test_low_seeds_are_refused():
    with pytest.raises(ValueError, match="seeds below 3000 belong to other milestones"):
        planted_case(2199)


@pytest.mark.parametrize("seed", range(3000, 3005))
def test_cases_are_valid_and_singable(seed):
    c = case(seed)
    HymnString.model_validate(c.string.model_dump())
    HymnString.model_validate(c.library.strings[-1].model_dump()) if c.library else None
    levels, lengths = written(c.string)
    assert [b - a for a, b in zip(levels, levels[1:])] == [b - a for a, b in zip(c.levels, c.levels[1:])]
    assert lengths == [float(x) for x in c.lengths]
    covered = [i for line in c.text.lines for i in range(line.first_syllable, line.last_syllable + 1)]
    assert covered == list(range(len(c.text.syllables)))
    if c.library:
        starts = len(re.findall(r"[^\s\[\]]+:", c.library.strings[-1].text))
        assert starts >= len(c.text.syllables)  # vowel labels aside, every syllable is written
    for realism in (False, True):
        given, times = miner_input(c, realism)
        assert len(times) == len(c.levels) == len(given.note_starts.notes)
        assert all(a < b for a, b in times)
        assert given.library == c.library


@pytest.mark.parametrize("seed", SEEDS)
def test_check_holds(seed):
    c = case(seed)
    assert check(c) == []
    assert len(c.levels) == len(c.lengths)
    for p in c.planted:
        assert len(p.occurrences) >= 2
        sizes = [b - a for a, b in p.occurrences]
        assert all(s >= GEN_MIN_NOTES for s in sizes)
        ends = [x for r in p.occurrences for x in r]
        assert ends == sorted(ends) and 0 <= ends[0] and ends[-1] <= len(c.levels)
        if p.kind == "near":
            assert max(sizes) >= GEN_MIN_NEAR
        elif p.seed != "text":
            assert len(set(sizes)) == 1 and 6 <= sizes[0] <= 9
        if p.kind in ("rising", "falling"):
            first = [c.levels[a] for a, _ in p.occurrences]
            step = 1 if p.kind == "rising" else -1
            assert all(step * (y - x) > 0 for x, y in zip(first, first[1:]))
        elif p.kind in ("exact", "near"):
            assert len({c.levels[a] for a, _ in p.occurrences}) == 1
    for d in c.distractors:
        for a, b in (d.source, d.copy):
            assert 0 <= a < b <= len(c.levels)


def _off_section(c) -> list[str]:
    """D13: the planted patterns with notes in more than one of the synthesiser's own sections (its timed sections,
    from the score it sings), each with the sections it touches."""
    score = build_score(parse_hymn(c.string.text), c.settings)

    def section(t):
        return next(k for k, s in enumerate(score.sections) if s.start <= t < s.end)

    out = []
    for p in c.planted:
        held = sorted({section(score.notes[i].start) for a, b in p.occurrences for i in range(a, b)})
        if len(held) > 1:
            out.append(f"{p.seed} {p.kind} {p.occurrences} in sections {held}")
    return out


@pytest.mark.parametrize("first", range(3000, 3150, 15), ids=lambda s: f"{s}-{s + 14}")
def test_every_planted_pattern_stays_in_one_synthesised_section(first):
    """D13 over every choose seed: all occurrences of a planted pattern sit in one section of the sung hymn."""
    off = {seed: bad for seed in range(first, first + 15) if (bad := _off_section(case(seed)))}
    assert off == {}


def test_check_catches_a_chance_repeat():
    for seed in SEEDS:
        c = case(seed)
        used = [False] * len(c.levels)
        for p in c.planted:
            for a, b in p.occurrences:
                used[a:b] = [True] * (b - a)
        for d in c.distractors:
            for a, b in (d.source, d.copy):
                used[a:b] = [True] * (b - a)
        free = [i for i in range(len(used) - 6) if not any(used[max(i - 1, 0) : i + 7])]
        if len(free) < 2:
            continue
        a = free[0]
        b = next((i for i in free if i >= a + 14), None)
        if b is None:
            continue
        levels, lengths = list(c.levels), list(c.lengths)
        for j in range(6):
            levels[b + j] = levels[a + j] - levels[a] + levels[b]
            lengths[b + j] = lengths[a + j]
        bad = check(replace(c, levels=tuple(levels), lengths=tuple(lengths)))
        assert any("unexplained" in problem for problem in bad)
        return
    pytest.fail("no case has two free background stretches")


def test_the_mix():
    cases = [case(s) for s in SEEDS]
    patterns = [p for c in cases for p in c.planted]
    for seed in ("text", "library", "audio"):
        assert sum(p.seed == seed for p in patterns) >= 5, seed
    for kind in ("exact", "near", "rising", "falling"):
        assert sum(p.kind == kind for p in patterns) >= 5, kind
    whats = [d.what for c in cases for d in c.distractors]
    for what in ("contour", "rhythm", "prefix", "text", "library"):
        assert whats.count(what) >= 3, what
    assert sum(len(c.settings.sections) == 2 for c in cases) >= 10
    assert all(2 <= len(c.planted) <= 5 and 1 <= len(c.distractors) <= 5 for c in cases)


def test_a_library_that_marks_fewer_than_all_the_rising_copies():
    partial = 0
    for c in (case(s) for s in SEEDS):
        for p in c.planted:
            if p.seed == "library" and p.kind in ("rising", "falling") and len(p.occurrences) >= 4:
                marked = len(re.findall(r"#1[+-]?\d*\[", c.library.strings[-1].text))
                assert 2 <= marked < len(p.occurrences)
                partial += 1
    assert partial >= 2


def test_miner_stays_inside_the_test_set():
    assert config.MIN_NOTES == GEN_MIN_NOTES
    assert config.MIN_NEAR == GEN_MIN_NEAR
    assert config.AUDIO_EDITS == GEN_AUDIO_EDITS
    assert config.SEEDED_EDITS == GEN_SEEDED_EDITS
    assert config.PITCH_TOL <= GEN_PITCH_TOL
    assert config.LENGTH_TOL <= GEN_LENGTH_TOL


def test_fingerprint():
    """The test set must not change after Task 5: a new digest needs the controller's approval."""
    digest = hashlib.sha256()
    for seed in SEEDS:
        c = case(seed)
        digest.update(repr([p.model_dump_json() for p in c.string.phrases]).encode())
        digest.update(repr(c.planted).encode())
        digest.update(repr([s.model_dump_json() for s in c.library.strings] if c.library else None).encode())
        digest.update(repr(c.distractors).encode())
        digest.update(repr((c.levels, c.lengths)).encode())
        digest.update(c.settings.model_dump_json().encode())
    assert digest.hexdigest() == FINGERPRINT


def test_background_chance_rate_is_pinned():
    rates = background_chance([3000, 3001])
    assert set(rates) == {"gen", "config"}
    assert rates["gen"].notes == rates["config"].notes == 2 * 110
    assert rates["gen"].per_100_notes == GEN_RATE
    assert rates["config"].per_100_notes == CONFIG_RATE
    assert rates["gen"].share_with_one == GEN_SHARE
    assert rates["config"].share_with_one == CONFIG_SHARE
    assert background_chance([3000, 3001]) == rates


def test_background_chance_rate_over_the_dev_seeds():
    rates = background_chance(range(3000, 3150))
    assert rates["gen"].per_100_notes == pytest.approx(0.20606, abs=1e-4)
    assert rates["gen"].share_with_one == pytest.approx(0.21333, abs=1e-4)
    # at the tuned config (Task 7: LENGTH_TOL 0.41, PITCH_TOL 0.4); 0.10303 and 0.10667 at the starting 0.45
    assert rates["config"].per_100_notes == pytest.approx(0.06061, abs=1e-4)
    assert rates["config"].share_with_one == pytest.approx(0.06667, abs=1e-4)


def test_distractor_closeness():
    seen = set()
    for seed in range(3000, 3010):
        c = case(seed)
        found = distractor_closeness(c)
        assert [f.what for f in found] == [d.what for d in c.distractors]
        for f in found:
            assert f.config >= f.gen > 0  # the miner's tolerances are tighter, so they need more widening
            if f.what in ("text", "library"):
                assert f.gen > 1.0  # outside the seeded tolerance, which check() guarantees
            seen.add(f.what)
    assert {"text", "library"} & seen


def test_closeness_is_inside_for_a_copy_that_equals_its_source():
    c = case(3000)
    d = c.distractors[0]
    clone = replace(c, distractors=(replace(d, copy=d.source),))
    [same] = distractor_closeness(clone)
    assert same.gen <= 1.0 and same.config <= 1.0


def test_identical_patterns_do_not_collide():
    kw = dict(seed="audio", kind="exact", body=[(0, 1, False)], occs=[], shifts=[0])
    a, b = _Pat(**kw), _Pat(**kw)
    assert a != b and [a, b].index(b) == 1
