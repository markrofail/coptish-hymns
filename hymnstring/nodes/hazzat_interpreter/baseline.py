"""The baseline writer (D11): notation from one phrase's evidence by rule, with no Claude call.

It writes no join, motifs or repeats, so it is the fallback when no try parses and the reference figure.
"""

from hymnstring.nodes.hazzat_interpreter import config
from hymnstring.nodes.hazzat_interpreter.evidence import Candidate, PhraseEvidence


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


def baseline_phrase(ev: PhraseEvidence) -> str:
    cands = list(ev.candidates)
    while cands and cands[0].kind == "pause":
        cands.pop(0)
    parts: list[str] = []
    after_note = False  # the event before is a note
    after_vibrato = False  # that note has a vibrato, whose wobble adds to the measured glide

    def move_of(c: Candidate) -> str:
        limit = config.ABRUPT_MS + (config.VIBRATO_GLIDE_MS if after_vibrato else 0)
        abrupt = c.glide_ms is not None and c.glide_ms < limit and after_note
        return _move(level_change(c.move_steps or 0.0), abrupt)

    i = 0
    while i < len(cands):
        c = cands[i]
        if c.kind == "pause":
            parts.append(f".{_length(c.length_hn)}")
            after_note = after_vibrato = False
            i += 1
            continue
        j = i
        while j < len(cands) and cands[j].kind == "note" and cands[j].length_hn < config.FAST_HALF_NOTES:
            j += 1
        if j - i >= 2:
            run = cands[i:j]
            if parts or move_of(run[0]):
                move = move_of(run[0]) if i > 0 else ""
                if move:
                    parts.append(move)
            beads = []
            for k, r in enumerate(run):
                if k:
                    beads.append(move_of(r))
                beads.append(f"{r.lyric}:*" if r.lyric else "*")
            parts.append(f">{_length(sum(r.length_hn for r in run))}{{" + " ".join(b for b in beads if b) + "}")
            after_note, after_vibrato = True, run[-1].vibrato_steps is not None
            i = j
            continue
        move = move_of(c) if i > 0 else ""
        if move:
            parts.append(move)
        body = ("~" if c.vibrato_steps is not None else "") + str(_length(c.length_hn))
        parts.append(f"{c.lyric}:{body}" if c.lyric else body)
        after_note, after_vibrato = True, c.vibrato_steps is not None
        i += 1
    return " ".join(parts)
