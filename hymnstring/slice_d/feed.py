"""Feeds stand-in corrections into a library through the review page's own save path (`save_fix`)."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from hymnstring.contracts import PreparedText, RenderInput, ReviewRecord
from hymnstring.library import LibraryError, default_root, is_stand_in, skeleton
from hymnstring.library.store import _folder_name
from hymnstring.review.fixes import FixRefused, apply_fix
from hymnstring.review.server import Session, save_fix
from hymnstring.slice_a.run import work_dir
from hymnstring.text import TextError
from hymnstring.slice_d.folders import SliceDError, refuse_inside_slice_c


@dataclass(frozen=True)
class Fed:
    library: Path
    fingerprint: str
    phrases: tuple[str, ...]


def read_corrections(path: Path) -> tuple[ReviewRecord, ...]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return tuple(TypeAdapter(list[ReviewRecord]).validate_python(payload))
    except json.JSONDecodeError as error:
        raise SliceDError(f"{path}: not JSON: {error}") from error
    except ValidationError as error:
        raise SliceDError(f"{path}: not a list of ReviewRecord: {' '.join(str(error).split())}") from error


def feed(run: Path, records: Sequence[ReviewRecord], library: Path, *, interpreter: str = "claude") -> Fed:
    run, library = Path(run), Path(library)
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
    session = Session(string=given.string, text=text, library_root=library, report=given.report,
                      recording=given.recording, syllable_times=given.syllable_times)
    for r in records:
        save_fix(session, phrase_id=r.phrase_id, after=r.after, comment="", reviewer=r.reviewer)
    return Fed(library, text.fingerprint, tuple(ids))
