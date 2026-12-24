"""The like-for-like round-trip helpers (stand-in, not a cantor)."""

import dataclasses

from hymnstring.contracts import HymnString
from hymnstring.slice_c.standin.compare import reader_step_by_verse, with_verse_steps, without_joins
from hymnstring.slice_c.standin.readings import Reading
from tests.test_slice_c_readings import SOUNDS, TEXT  # noqa: F401
from tests.test_slice_c_trace import P1, chain_of, make_run, reading


def test_without_joins_drops_every_join():
    body = chain_of(P1).phrases[0].notation
    chain = HymnString.model_validate({"format_version": 1, "phrases": [
        {"phrase_id": "p1", "direction": "ltr", "notation": body},
        {"phrase_id": "p2", "direction": "ltr", "notation": "= " + body}]})
    plain = without_joins(chain)
    assert [p.phrase_id for p in plain.phrases] == ["p1", "p2"]
    assert [p.notation for p in plain.phrases] == [body, body]


def test_the_readers_step_is_the_median_for_the_verse():
    a = Reading("A", {"p1": reading(P1, step=160.0)})
    b = Reading("B", {"p1": dataclasses.replace(reading(P1, step=180.0))})
    assert reader_step_by_verse(a, b, TEXT) == {0: 170.0}


def test_the_step_sections_follow_the_verses(tmp_path):
    run, _, _ = make_run(tmp_path, P1)
    out = with_verse_steps(run, {0: 170.0})
    assert [s.step_cents for s in out.step.sections] == [170.0]
    assert out.step.sections[0].start_s == 0.0 and out.step.sections[0].end_s > run.times.syllables[-1].start_s
