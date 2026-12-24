import re
from pathlib import Path

from hymnstring.contracts import HymnString, LibraryEntry, ReviewRecord
from hymnstring.contracts.judgement import PhraseString
from hymnstring.nodes.hazzat_interpreter.evidence import evidence_text, hymn_evidence
from hymnstring.nodes.hazzat_interpreter.prompt import (
    SCHEMA,
    SYSTEM,
    PhraseRequest,
    Try,
    library_lines,
    user_message,
)
from hymnstring.nodes.round_trip_check import MISMATCH, RESOLUTION
from hymnstring.notation import parse_hymn, parse_line, validate, write_line
from tests.interpreter_helpers import given

ROOT = Path(__file__).parent.parent
LINES = ["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"]
# whole words only: the Coptic text and labels such as n1 or s0 never match
FORBIDDEN = re.compile(r"\b(hz|cents?|bpm|semitones?)\b|\b[A-G][#b♯♭]?[0-9]\b", re.IGNORECASE)


def _so_far() -> tuple[PhraseString, ...]:
    return (PhraseString(phrase_id="p1", direction="ltr", notation=LINES[0]),)


def _request(tries=(), library=()) -> PhraseRequest:
    _, ev = hymn_evidence(given(LINES))
    return PhraseRequest(evidence=ev, so_far=_so_far(), tries=tuple(tries), library=tuple(library))


def _example_lines() -> list[str]:
    blocks = re.findall(r"```notation\n(.*?)```", SYSTEM, flags=re.DOTALL)
    return [line for block in blocks for line in block.splitlines() if line.strip()]


def test_system_is_exactly_prompt_md():
    path = ROOT / "hymnstring" / "nodes" / "hazzat_interpreter" / "prompt.md"
    assert SYSTEM == path.read_text(encoding="utf-8")


def test_examples_in_the_prompt_are_canonical():
    lines = _example_lines()
    assert len(lines) >= 5
    for line in lines:
        text = f"p2 ltr: {line}"
        assert write_line(parse_line(text)) == text, line
    spec = (ROOT / "hymnstring" / "notation" / "SPEC.md").read_text(encoding="utf-8")
    demo = next(line for line in spec.splitlines() if line.startswith("p1 ltr: #1[A:2"))
    assert demo.removeprefix("p1 ltr: ") in lines


def test_examples_in_the_prompt_are_valid():
    for line in _example_lines():
        assert validate(parse_hymn(f"p1 ltr: 2\np2 ltr: {line}")) == [], line


def test_each_example_has_one_line_of_evidence_before_it():
    for match in re.finditer(r"([^\n]*)\n```notation\n", SYSTEM):
        assert match.group(1).strip() and not match.group(1).startswith("```"), match.group(0)


def test_prompt_states_the_rules():
    for phrase in ("1.5 steps", "half note", "abrupt", "not faults in your string", '"notation"'):
        assert phrase in SYSTEM, phrase
    assert len(SYSTEM) <= 14000


def test_prompt_lists_the_eleven_validity_rules():
    section = SYSTEM.split("refused when", 1)[1]
    for n in range(1, 12):
        assert re.search(rf"^{n}\. ", section, flags=re.MULTILINE), n


def test_schema():
    assert SCHEMA["type"] == "object"
    assert set(SCHEMA["properties"]) == {"notation", "reason"}
    assert SCHEMA["required"] == ["notation", "reason"]
    assert SCHEMA["additionalProperties"] is False
    assert SCHEMA["properties"]["notation"] == {"type": "string", "minLength": 1}


def test_user_message_has_the_evidence_and_the_task():
    request = _request()
    message = user_message(request)
    assert evidence_text(request.evidence) in message
    assert f"p1 ltr: {LINES[0]}" in message
    assert "Hymn so far:" in message
    assert message.endswith("Write phrase p2.")
    assert "Try 1" not in message and "Doubts" not in message


def test_parts_come_in_order_separated_by_blank_lines():
    request = _request(tries=[Try("2 ^ 2", True, False, ("pitch: x",), ("step suspect: y",))],
                       library=["earlier string: p2 ltr: v ⲟ:4 ^ 2"])
    message = user_message(request)
    order = [evidence_text(request.evidence), "Hymn so far:", "earlier string:", "Try 1 wrote: `2 ^ 2`",
             "Doubts about the step and pulse measurements (not faults in your string):", "Write phrase p2."]
    places = [message.index(part) for part in order]
    assert places == sorted(places)
    for part in order[1:]:
        assert f"\n\n{part}" in message, part


def test_first_phrase_says_so():
    ev, _ = hymn_evidence(given(LINES))
    message = user_message(PhraseRequest(evidence=ev, so_far=(), tries=(), library=()))
    assert "This is the first phrase." in message
    assert "Hymn so far:" not in message
    assert message.endswith("Write phrase p1.")


def test_user_message_shows_earlier_tries_with_errors():
    tries = (
        Try("2 ^", False, False, ("the phrase ends on a move",)),
        Try("2 ^ 2", True, False, ("pitch: median error 0.61 steps",), ("step suspect: …",), ("pulse unit suspect: …",)),
    )
    message = user_message(_request(tries))
    assert "Try 1 wrote: `2 ^`" in message
    assert "Try 2 wrote: `2 ^ 2`" in message
    assert "the phrase ends on a move" in message
    assert "pitch: median error 0.61 steps" in message
    heading = message.index("not faults in your string")
    assert message.index("step suspect: …") > heading
    assert message.index("pulse unit suspect: …") > heading
    assert message.index("Try 2 wrote") < heading < message.index("Write phrase p2.")


def test_doubts_come_from_the_last_try_only():
    tries = (
        Try("2 ^ 2", True, False, ("pitch: a",), ("step suspect: old",)),
        Try("2 ^2 2", True, False, ("pitch: b",), ("step not confirmed: new",)),
    )
    message = user_message(_request(tries))
    assert "step not confirmed: new" in message
    assert "step suspect: old" not in message


def test_notes_that_are_not_doubts_are_left_out():
    tries = (Try("2 ^ 2", True, False, ("pitch: a",), (), (RESOLUTION, MISMATCH)),)
    message = user_message(_request(tries))
    assert RESOLUTION not in message and MISMATCH not in message
    assert "Doubts" not in message


def test_not_doubts_are_left_out_of_caveats_too():
    tries = (Try("2 ^ 2", True, False, ("pitch: a",), (MISMATCH, RESOLUTION), (RESOLUTION,)),)
    message = user_message(_request(tries))
    assert RESOLUTION not in message and MISMATCH not in message
    assert "Doubts" not in message


def test_cents_may_reach_a_retry_through_the_step_suspect_caveat():
    tries = (Try("2 ^ 2", True, False, ("pitch: a",), ("step suspect: about 90 cents",)),)
    assert "cents" in user_message(_request(tries))


def test_a_raw_answer_over_two_lines_stays_on_its_try_line():
    message = user_message(_request([Try("2\n2", False, False, ("write one line only",))]))
    assert "Try 1 wrote: `2\\n2`" in message


def test_user_message_is_deterministic():
    tries = [Try("2 ^ 2", True, False, ("pitch: x",), ("step suspect: y",), ("pulse unit suspect: z",))]
    assert user_message(_request(tries, ["l"])) == user_message(_request(tries, ["l"]))


def test_first_try_message_has_no_absolute_units():
    for ev in hymn_evidence(given(["ⲁ:2 ^ ⲉ:~2 .2 v >1{ⲟ:* *} 2", "!v2 ⲡⲉ:4 ^2 1"])):
        message = user_message(PhraseRequest(evidence=ev, so_far=_so_far() if ev.index else (), tries=(), library=()))
        assert not FORBIDDEN.search(message), FORBIDDEN.search(message)


def test_library_message_carries_the_library_lines():
    message = user_message(_request(library=["earlier string: p2 ltr: v ⲟ:4 ^ 2", "cantor correction: a → b"]))
    assert "earlier string: p2 ltr: v ⲟ:4 ^ 2" in message
    assert "cantor correction: a → b" in message


def _entry(comment: str = "the fall is a corner") -> LibraryEntry:
    old = HymnString(format_version=1, phrases=(
        PhraseString(phrase_id="p1", direction="ltr", notation="ⲁ:2 ^ ⲉ:2"),
        PhraseString(phrase_id="p2", direction="ltr", notation="v ⲟ:2 2"),
    ))
    new = HymnString(format_version=1, phrases=(
        PhraseString(phrase_id="p1", direction="ltr", notation="ⲁ:2 ^ ⲉ:2"),
        PhraseString(phrase_id="p2", direction="ltr", notation="v ⲟ:4 ^ 2"),
    ))
    fix = ReviewRecord(format_version=1, fingerprint="f", phrase_id="p2", before="v ⲟ:4 ^ 2", after="!v ⲟ:4 ^ 2",
                       comment=comment, reviewer="cantor", caused_by=None)
    other = ReviewRecord(format_version=1, fingerprint="f", phrase_id="p1", before="ⲁ:2 ^ ⲉ:2", after="ⲁ:2 ^2 ⲉ:2",
                         comment="", reviewer="cantor", caused_by=None)
    return LibraryEntry(fingerprint="f", strings=(old, new), corrections=(fix, other))


def test_library_lines():
    lines = library_lines(_entry(), "p2")
    text = "\n".join(lines)
    assert "v ⲟ:4 ^ 2" in text  # the latest string's p2
    assert "v ⲟ:2 2" not in text
    assert "v ⲟ:4 ^ 2 → !v ⲟ:4 ^ 2 (the fall is a corner)" in text
    assert "ⲁ:2 ^2 ⲉ:2" not in text  # p1's correction
    assert library_lines(None, "p2") == ()


def test_library_lines_without_a_comment_or_the_phrase():
    assert "v ⲟ:4 ^ 2 → !v ⲟ:4 ^ 2" in library_lines(_entry(comment=""), "p2")[-1]
    assert not library_lines(_entry(comment=""), "p2")[-1].endswith(")")
    assert library_lines(_entry(), "p9") == ()


def test_join_rule_never_allows_a_bare_tick():
    system = SYSTEM
    assert "`!^`/`!v` only when abrupt, never a bare `!`" in system
    assert "`!` only when abrupt with no gap" not in system
    assert "the format allows vowel labels; you don't write them" in system


def test_abrupt_is_judged_against_the_hymns_slope_glide():
    assert "write `!` when the glide is under half its expect value; otherwise a slope." in SYSTEM
    assert "A move straight after a pause, or with glide `-`, is a slope." in SYSTEM
    assert "A move whose glide has no expect is a slope." in SYSTEM  # a hymn with no slope glide measured
    for gone in ("Smooth glides are usually 20–60 ms", "a very long one (over 100 ms, often from vibrato)",
                 "near 0 ms where the phrase's other moves glide"):
        assert gone not in SYSTEM, gone


def test_prompt_carries_the_r2_sentences():
    assert ("A run of candidates under 0.75 is one fast group whatever syllables its beads carry; "
            "still start a new group where the bead length changes") in SYSTEM
    assert ("End a note where its contour turns `·` or its syllable ends before a gap, "
            "even if the next candidate starts later") in SYSTEM
    assert "voiced to" in SYSTEM and "nothing sung until" in SYSTEM


def test_prompt_has_no_contour_inside_line():
    assert "contour inside" not in SYSTEM


def _stand_in(entry, index=0):
    from hymnstring.library import STAND_IN
    fixes = list(entry.corrections)
    fixes[index] = fixes[index].model_copy(update={"reviewer": STAND_IN})
    return entry.model_copy(update={"corrections": tuple(fixes)})


def test_stand_in_corrections_are_labelled_not_cantor():
    lines = library_lines(_stand_in(_entry(comment="")), "p2")
    assert lines[-1] == "stand-in correction (not a cantor): v ⲟ:4 ^ 2 → !v ⲟ:4 ^ 2"
    assert not any(line.startswith("cantor correction:") for line in lines)


def test_cantor_corrections_keep_their_label():
    assert library_lines(_entry(), "p2")[-1] == "cantor correction: v ⲟ:4 ^ 2 → !v ⲟ:4 ^ 2 (the fall is a corner)"


def test_a_mixed_library_labels_each_fix_by_its_reviewer():
    from hymnstring.library import STAND_IN
    entry = _entry(comment="")
    cantor = entry.corrections[0].model_copy(update={"after": "v ⲟ:4 ^2 2"})
    stand_in = entry.corrections[0].model_copy(update={"reviewer": STAND_IN})
    lines = library_lines(entry.model_copy(update={"corrections": (cantor, stand_in)}), "p2")
    assert lines[-2] == "cantor correction: v ⲟ:4 ^ 2 → v ⲟ:4 ^2 2"
    assert lines[-1] == "stand-in correction (not a cantor): v ⲟ:4 ^ 2 → !v ⲟ:4 ^ 2"


def test_fix_afters():
    from hymnstring.nodes.hazzat_interpreter.prompt import fix_afters
    assert fix_afters(_entry(), "p2") == ("!v ⲟ:4 ^ 2",)
    assert fix_afters(_entry(), "p9") == () and fix_afters(None, "p2") == ()
