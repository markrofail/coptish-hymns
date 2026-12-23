"""The baseline writer (D11): notation from one phrase's evidence by rule, with no Claude call.

It writes no join, motifs or repeats, so it is the fallback when no try parses and the reference figure.
A syllable with no note candidate gets a length-1 placeholder note, so the phrase always writes every syllable once, in order.
"""

from dataclasses import replace

from hymnstring.nodes.hazzat_interpreter import config
from hymnstring.nodes.hazzat_interpreter.evidence import Candidate, PhraseEvidence, SyllableView


def level_change(steps: float) -> int:
    """Levels for a measured move: none below SAME_STEPS, one below LEAP_STEPS, else the nearest whole number."""
    size = abs(steps)
    if size < config.SAME_STEPS:
        return 0
    levels = 1 if size < config.LEAP_STEPS else int(size + 0.5)
    return levels if steps > 0 else -levels


def _length(hn: float) -> int:
    return max(1, round(hn))


def _move(change: int, abrupt: bool) -> str:
    if change == 0:
        return ""
    return ("!" if abrupt else "") + ("^" if change > 0 else "v") + (str(abs(change)) if abs(change) > 1 else "")


def _with_placeholders(cands: list[Candidate], syllables: tuple[SyllableView, ...]) -> list[Candidate]:
    """Each syllable with no lyric-bearing candidate gets a length-1 note, just before the first lyric-bearing
    candidate of a later syllable, or at the end."""
    out = list(cands)
    for view in syllables:
        if any(c.lyric and c.syllable == view.index for c in out):
            continue
        at = next((k for k, c in enumerate(out) if c.lyric and c.syllable is not None and c.syllable > view.index),
                  len(out))
        out.insert(at, Candidate(
            number=0, kind="note", start_hn=view.start_hn, length_hn=1.0, syllable=view.index, lyric=view.lyric,
            steps=None, move_steps=None, glide_ms=None, vibrato_steps=None, cause="placeholder", confidence=0.0))
    return out


def baseline_phrase(ev: PhraseEvidence) -> str:
    cands = list(ev.candidates)
    while cands and cands[0].kind == "pause":
        cands.pop(0)
    if config.CLIP_LAST_NOTE and cands and ev.index == ev.phrase_count - 1 and ev.syllables \
            and cands[-1].kind == "note":
        # the hymn's last note runs on to the end of the recording; its syllable ends it
        last = ev.syllables[-1]
        room = last.start_hn + last.length_hn - cands[-1].start_hn
        if 0 < room < cands[-1].length_hn:
            cands[-1] = replace(cands[-1], length_hn=room)
    if not cands:  # no note to write from: a plain note per syllable keeps the phrase valid and the text right
        return " ".join(f"{s.lyric}:1" for s in ev.syllables) or "1"
    cands = _with_placeholders(cands, ev.syllables)
    parts: list[str] = []
    after_note = False  # the event before is a note

    def move_of(c: Candidate) -> str:
        abrupt = c.glide_ms is not None and c.glide_ms < config.ABRUPT_MS and after_note
        return _move(level_change(c.move_steps or 0.0), abrupt)

    i = 0
    while i < len(cands):
        c = cands[i]
        if c.kind == "pause":
            parts.append(f".{_length(c.length_hn)}")
            after_note = False
            i += 1
            continue
        j = i
        while j < len(cands) and cands[j].kind == "note" and cands[j].length_hn < config.FAST_HALF_NOTES:
            if config.SPLIT_BEAD_TOL is not None and j > i and \
                    abs(cands[j].length_hn - cands[j - 1].length_hn) > config.SPLIT_BEAD_TOL:
                break  # the bead length changes: a new group starts
            j += 1
        if j - i >= 2:
            run = cands[i:j]
            if i > 0 and move_of(run[0]):
                parts.append(move_of(run[0]))
            beads = []
            for k, r in enumerate(run):
                if k:
                    beads.append(move_of(r))
                beads.append(f"{r.lyric}:*" if r.lyric else "*")
            parts.append(f">{_length(sum(r.length_hn for r in run))}{{" + " ".join(b for b in beads if b) + "}")
            after_note = True
            i = j
            continue
        if i > 0 and move_of(c):
            parts.append(move_of(c))
        body = ("~" if c.vibrato_steps is not None else "") + str(_length(c.length_hn))
        parts.append(f"{c.lyric}:{body}" if c.lyric else body)
        after_note = True
        i += 1
    return " ".join(parts)
