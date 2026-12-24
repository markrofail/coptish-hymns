"""Run 2's settling packet: reader C is asked again only about phrases whose proposals changed (stand-in, not a
cantor). Where run 2's proposals for a phrase equal run 1's (same labels, sources and notations, since the labels use
the same salt), C's run-1 decision is reused verbatim."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from hymnstring.contracts import HymnString, PreparedText, Sounds
from hymnstring.library.reviewers import STAND_IN
from hymnstring.slice_c.standin.readings import Reading
from hymnstring.slice_c.standin.settle import (
    SettleError,
    _agree,
    proposals,
    settling_key,
    write_settling_packet,
)
from hymnstring.slice_d.folders import SliceDError, is_same_or_inside, refuse_inside_slice_c
from hymnstring.slice_b.stages import write_json

SALT = "slice-c"


def _order(ids) -> tuple[str, ...]:
    return tuple(sorted(ids, key=lambda x: (len(x), x)))


def split_by_key(old_key: dict, new_key: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(reused, ask) over the new key's phrases: reused when the phrase's entry is the same as the old key's."""
    reused = [pid for pid in new_key if new_key[pid] == old_key.get(pid)]
    ask = [pid for pid in new_key if pid not in reused]
    return _order(reused), _order(ask)


def _entries(old_files: Sequence[Path]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for path in map(Path, old_files):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SliceDError(f"{path}: cannot read C's decisions: {error}") from None
        entries = data.get("decisions") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise SliceDError(f"{path}: decisions must be a list")
        for entry in entries:
            if isinstance(entry, dict) and "phrase_id" in entry:
                found.setdefault(entry["phrase_id"], entry)
    return found


def reused_decisions(old_files: Sequence[Path], reused: Sequence[str]) -> dict:
    """A decisions file for `read_decisions` holding C's old entries for the reused phrases, verbatim."""
    found = _entries(old_files)
    if missing := [pid for pid in reused if pid not in found]:
        raise SliceDError(f"C's run-1 decisions have no entry for {', '.join(missing)}")
    return {"adjudicator": "C", "label": STAND_IN, "reused_from": [str(p) for p in old_files],
            "decisions": [found[pid] for pid in reused]}


@dataclass(frozen=True)
class Run2Packet:
    reused: tuple[str, ...]
    ask: tuple[str, ...]


def _read_run(run: Path, interpreter: str) -> tuple[HymnString, PreparedText, Sounds]:
    run = Path(run)
    try:
        return (HymnString.model_validate_json((run / interpreter / "hazzat_interpreter.out.json")
                                               .read_text(encoding="utf-8")),
                PreparedText.model_validate_json((run / "text_prep.out.json").read_text(encoding="utf-8")),
                Sounds.model_validate_json((run / "pronunciation.out.json").read_text(encoding="utf-8")))
    except (OSError, ValidationError) as error:
        raise SliceDError(f"{run}: cannot read the run's files: {' '.join(str(error).split())}") from None


def _key_now(chain, a, b, text, sounds) -> dict:
    shown = proposals(chain, a, b, text, sounds, SALT)
    return settling_key({pid: rows for pid, rows in shown.items() if not _agree(a, b, pid)})


def write_run2_packet(run: Path, interpreter: str, packet: Path, a: Reading, b: Reading, old_key: dict,
                      old_decision_files: Sequence[Path], out: Path, key: Path, reused_out: Path) -> Run2Packet:
    """The packet for C about run 2: only the phrases whose proposals changed since run 1. The key at `key` covers
    every phrase A and B disagree on. C's old decisions for the rest go to `reused_out`."""
    for path, what in ((out, "--out"), (key, "--key"), (reused_out, "--reused")):
        refuse_inside_slice_c(path, what)
    if is_same_or_inside(reused_out, out):
        raise SliceDError(f"--reused {reused_out}: inside --out {out}, the packet C sees")
    chain, text, sounds = _read_run(run, interpreter)
    reused, ask = split_by_key(old_key, _key_now(chain, a, b, text, sounds))
    if not ask:
        raise SliceDError("no phrase's proposals changed since run 1, so there is nothing to ask C")
    held = reused_decisions(old_decision_files, reused)
    try:
        write_settling_packet(chain, a, b, text, sounds, packet, out, key, SALT, only=ask)
    except SettleError as error:
        raise SliceDError(str(error)) from None
    write_json(Path(reused_out), held)
    return Run2Packet(reused, ask)


def write_retest_packet(run1: Path, interpreter: str, packet: Path, a: Reading, b: Reading, old_key: dict,
                        phrases: Sequence[str], out: Path, key: Path) -> tuple[str, ...]:
    """A packet over run 1's chain for the given phrases only, refused unless each phrase's proposals are exactly
    what C saw in Slice C."""
    refuse_inside_slice_c(out, "--out")
    refuse_inside_slice_c(key, "--key")
    chain, text, sounds = _read_run(run1, interpreter)
    now = _key_now(chain, a, b, text, sounds)
    wanted = _order(set(phrases))
    for pid in wanted:
        if pid not in now or now[pid] != old_key.get(pid):
            raise SliceDError(f"{pid}: its proposals now differ from the ones C saw in Slice C (or A and B agree "
                              "on it): the retest would show C something new")
    try:
        write_settling_packet(chain, a, b, text, sounds, packet, out, key, SALT, only=wanted)
    except SettleError as error:
        raise SliceDError(str(error)) from None
    return wanted
