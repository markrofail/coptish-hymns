"""Feeds stand-in corrections into a library through the review page's own save path (`save_fix`)."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from hymnstring.contracts import HymnString, PhraseApproval, PreparedText, RenderInput, ReviewRecord
from hymnstring.library import STAND_IN, Library, LibraryError, default_root, is_stand_in, skeleton
from hymnstring.library.store import _folder_name
from hymnstring.notation import FlatNote, NotationError, Syllable, parse_hymn, validate, walk_chains, write_line
from hymnstring.review.fixes import FixRefused, apply_fix
from hymnstring.review.server import Session, save_fix
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c.standin.readings import tokens_of
from hymnstring.text import TextError
from hymnstring.slice_d.folders import SliceDError, refuse_inside_slice_c


@dataclass(frozen=True)
class Fed:
    library: Path
    fingerprint: str
    phrases: tuple[str, ...]
    approvals: int = 0


def read_corrections(path: Path) -> tuple[ReviewRecord, ...]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return tuple(TypeAdapter(list[ReviewRecord]).validate_python(payload))
    except json.JSONDecodeError as error:
        raise SliceDError(f"{path}: not JSON: {error}") from error
    except ValidationError as error:
        raise SliceDError(f"{path}: not a list of ReviewRecord: {' '.join(str(error).split())}") from error


def read_recording(run: Path) -> str:
    path = Path(run) / "audio.sha256"
    try:
        digest = path.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise SliceDError(f"{path}: cannot read the recording's digest: {error}") from error
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise SliceDError(f"{path}: not a sha256 (64 lowercase hex characters)")
    return digest


def _approvals(path: Path, chain: HymnString, text: PreparedText, fixed, fix_ids: Sequence[str]) -> list[tuple[str, str]]:
    """(phrase_id, notation) for each accepted phrase of a review's settled.json, checked against the string the
    fixes would leave: the notation must parse and write one syllable per syllable of the phrase's text line."""
    try:
        phrases = json.loads(Path(path).read_text(encoding="utf-8"))["phrases"]
        wanted = [(pid, e["notation"]) for pid, e in phrases.items() if e["accepted"] is True]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise SliceDError(f"{path}: not a settled.json: {error!r}") from error
    found = []
    for pid, notation in wanted:
        index = next((i for i, p in enumerate(fixed.phrases) if p.phrase_id == pid), None)
        if pid in fix_ids:
            raise SliceDError(f"{pid}: the phrase has a fix and an accepted verdict; the fix would win")
        if index is None or index >= len(text.lines):
            raise SliceDError(f"{pid}: the run's string has no such phrase (approval)")
        if not isinstance(notation, str) or not notation.strip():
            raise SliceDError(f"{pid}: the settled notation is empty (approval)")
        lines = [f"{p.phrase_id} {p.direction}: {notation.strip() if p.phrase_id == pid else p.notation}"
                 for p in fixed.phrases]
        try:
            hymn = parse_hymn("\n".join(lines))
        except NotationError as error:
            raise SliceDError(f"{pid}: the settled notation does not parse: {' '.join(str(error).split())}") from error
        written = sum(1 for c in walk_chains(hymn) if c.index == index for e in c.flat.events
                      if isinstance(e, FlatNote) and isinstance(e.lyric, Syllable))
        line = text.lines[index]
        if written != line.last_syllable - line.first_syllable + 1:
            raise SliceDError(f"{pid}: the settled notation writes {written} syllables but the text line has "
                              f"{line.last_syllable - line.first_syllable + 1}")
        theirs = next((p.notation for p in chain.phrases if p.phrase_id == pid), None)
        if theirs is None or tokens_of(theirs) != tokens_of(notation.strip()):
            raise SliceDError(f"{pid}: the settled notation is not the run's phrase (another run's settled.json?)")
        phrase = hymn.phrases[index]
        found.append((pid, write_line(phrase)[len(f"{phrase.phrase_id} {phrase.direction}: "):]))
    return found


def feed(run: Path, records: Sequence[ReviewRecord], library: Path, *, interpreter: str = "claude",
         approvals: Path | None = None) -> Fed:
    run, library = Path(run), Path(library)
    recording = read_recording(run)
    for r in records:
        if not is_stand_in(r.reviewer):
            raise SliceDError(f"{r.phrase_id}: reviewer {r.reviewer!r} is not the stand-in (stand-in, not a cantor)")
    ids = [r.phrase_id for r in records]
    for pid in sorted(set(ids)):
        if ids.count(pid) > 1:
            raise SliceDError(f"{pid}: more than one fix for the phrase")
    here = library.resolve()
    for default in (default_root().resolve(), (work_dir() / "library").resolve()):
        if here == default or default in here.parents:
            raise SliceDError(f"--library {library}: that is, or is inside, the default library {default}; "
                              "stand-in fixes go to a separate one")
    refuse_inside_slice_c(library, "--library")
    try:
        text = PreparedText.model_validate_json((run / "text_prep.out.json").read_text(encoding="utf-8"))
        given = RenderInput.model_validate_json((run / interpreter / "render.in.json").read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise SliceDError(f"{run}: cannot read the run's text or string: {' '.join(str(error).split())}") from error
    notation = {p.phrase_id: p.notation for p in given.string.phrases}
    for r in records:
        if r.fingerprint != text.fingerprint:
            raise SliceDError(f"{r.phrase_id}: fingerprint {r.fingerprint!r} is not this run's {text.fingerprint!r}")
        if r.phrase_id not in notation:
            raise SliceDError(f"{r.phrase_id}: the run's string has no such phrase")
        if r.before != notation[r.phrase_id]:
            raise SliceDError(f"{r.phrase_id}: 'before' is not the notation in {run / interpreter / 'render.in.json'}")
    try:
        _folder_name(text.fingerprint)
        skeleton(text)
    except (LibraryError, TextError) as error:
        raise SliceDError(f"{run}: the library would refuse this text: {' '.join(str(error).split())}") from error
    trial = given.string  # dry run of the whole sequence: nothing is saved unless every fix applies
    for r in records:
        try:
            trial, _ = apply_fix(trial, text, phrase_id=r.phrase_id, after=r.after, comment="", reviewer=r.reviewer)
        except FixRefused as error:
            raise SliceDError(f"{r.phrase_id}: the fix is refused: {' '.join(str(error).split())}") from error
    wanted = []
    if approvals is not None:
        try:
            chain = HymnString.model_validate_json(
                (run / interpreter / "hazzat_interpreter.out.json").read_text(encoding="utf-8"))
        except (OSError, ValidationError) as error:
            raise SliceDError(f"{run}: cannot read the run's chain: {' '.join(str(error).split())}") from error
        wanted = _approvals(approvals, chain, text, trial, ids)
    for pid, notation in wanted:  # the approval must build as a contract too
        try:
            PhraseApproval(format_version=1, fingerprint=text.fingerprint, phrase_id=pid, notation=notation,
                           reviewer=STAND_IN, recording=recording)
        except ValidationError as error:
            raise SliceDError(f"{pid}: cannot be approved: {' '.join(str(error).split())}") from error
    session = Session(string=given.string, text=text, library_root=library, report=given.report,
                      recording=given.recording, syllable_times=given.syllable_times)
    for r in records:
        save_fix(session, phrase_id=r.phrase_id, after=r.after, comment="", reviewer=r.reviewer, recording=recording)
    for pid, notation in wanted:
        Library(library).add_approval(text, PhraseApproval(
            format_version=1, fingerprint=text.fingerprint, phrase_id=pid, notation=notation, reviewer=STAND_IN,
            recording=recording))
    return Fed(library, text.fingerprint, tuple(ids), len(wanted))
