"""The hymn library on disk: one folder per hymn, found by its text."""

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from hymnstring.contracts.judgement import HymnString, LibraryEntry, PhraseApproval, ReviewRecord
from hymnstring.contracts.text import PreparedText
from hymnstring.library.match import compare, same_hymn, skeleton
from hymnstring.text import TextError

T = TypeVar("T", bound=BaseModel)

_FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")


class LibraryError(Exception):
    """A library file cannot be read; the message names the file."""


@dataclass(frozen=True)
class Found:
    entry: LibraryEntry
    score: float


def default_root() -> Path:
    return Path(os.environ.get("HYMNSTRING_LIBRARY", "work/library"))


def _dump(model: BaseModel) -> str:
    return model.model_dump_json(indent=2, ensure_ascii=False) + "\n"


def _write_atomically(path: Path, content: str) -> None:
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _read(path: Path, model: type[T]) -> T:
    try:
        raw = path.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise LibraryError(f"cannot read {path}: {error}") from error
    try:
        return model.model_validate_json(raw)
    except ValidationError as error:
        raise LibraryError(f"{path} is not valid: {error}") from error


def _folder_name(fingerprint: str) -> str:
    """The folder a fingerprint names, once it is known to be a hash and nothing else."""
    if not _FINGERPRINT.fullmatch(fingerprint):
        raise LibraryError(f"fingerprint {fingerprint!r} is not sha256: and 64 lowercase hex digits, so it names no folder")
    return fingerprint.removeprefix("sha256:")


def _check_folder(path: Path, fingerprint: str) -> None:
    if fingerprint != "sha256:" + path.parent.name:
        raise LibraryError(f"{path} holds fingerprint {fingerprint}, not sha256:{path.parent.name}")


class Library:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _stored(self) -> list[tuple[LibraryEntry, tuple[str, ...]]]:
        """Each entry, with the skeleton of its text."""
        if not self.root.is_dir():
            return []
        stored = []
        for folder in sorted(self.root.iterdir()):
            entry_path, text_path = folder / "entry.json", folder / "text.json"
            if not entry_path.is_file():
                continue
            entry = _read(entry_path, LibraryEntry)
            _check_folder(entry_path, entry.fingerprint)
            text = _read(text_path, PreparedText)
            _check_folder(text_path, text.fingerprint)
            try:
                words = skeleton(text)
            except TextError as error:
                raise LibraryError(
                    f"{text_path}: today's text prep refuses it, so it may have been made under older text-prep rules: {error}"
                ) from error
            stored.append((entry, words))
        return stored

    def find(self, text: PreparedText) -> Found | None:
        mine = skeleton(text)
        best: Found | None = None
        for entry, words in self._stored():
            comparison = compare(mine, words)
            if not same_hymn(comparison):
                continue
            better = best is None or (comparison.score, best.entry.fingerprint) > (best.score, entry.fingerprint)
            if better:
                best = Found(entry, comparison.score)
        return best

    def lookup(self, text: PreparedText) -> LibraryEntry | None:
        found = self.find(text)
        return found.entry if found else None

    def _save(self, entry: LibraryEntry, text: PreparedText | None) -> None:
        """Saves the entry, and with a new one its text, which must not land on an existing entry."""
        folder = self.root / _folder_name(entry.fingerprint)
        if text is not None and (folder / "entry.json").exists():
            raise LibraryError(
                f"{folder / 'entry.json'} already exists under fingerprint {entry.fingerprint}, but its text doesn't match"
                " the one being added: not overwriting it"
            )
        folder.mkdir(parents=True, exist_ok=True)
        if text is not None:
            _write_atomically(folder / "text.json", _dump(text))
        _write_atomically(folder / "entry.json", _dump(entry))

    def _entry_for(self, text: PreparedText) -> tuple[LibraryEntry, bool]:
        found = self.find(text)
        if found:
            return found.entry, False
        return LibraryEntry(fingerprint=text.fingerprint, strings=(), corrections=()), True

    def add_string(self, text: PreparedText, string: HymnString) -> LibraryEntry:
        entry, new = self._entry_for(text)
        if string not in entry.strings:
            entry = entry.model_copy(update={"strings": (*entry.strings, string)})
        self._save(entry, text if new else None)
        return entry

    def add_correction(self, text: PreparedText, correction: ReviewRecord) -> LibraryEntry:
        entry, new = self._entry_for(text)
        correction = correction.model_copy(update={"fingerprint": entry.fingerprint})
        if correction not in entry.corrections:
            entry = entry.model_copy(update={"corrections": (*entry.corrections, correction)})
        self._save(entry, text if new else None)
        return entry

    def add_approval(self, text: PreparedText, approval: PhraseApproval) -> LibraryEntry:
        entry, new = self._entry_for(text)
        approval = approval.model_copy(update={"fingerprint": entry.fingerprint})
        if approval not in entry.approvals:
            entry = entry.model_copy(update={"approvals": (*entry.approvals, approval)})
        self._save(entry, text if new else None)
        return entry
