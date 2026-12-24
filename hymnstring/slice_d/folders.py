"""Folder rules for Slice D: nothing is written inside work/slice-c, and run 2 starts from run 1's stage files."""

import shutil
from pathlib import Path

from hymnstring.slice_a.run import work_dir


class SliceDError(ValueError):
    """A refusal; the message names the file, phrase or path."""


def refuse_inside_slice_c(path: Path, what: str) -> None:
    protected = (work_dir() / "slice-c").resolve()
    resolved = Path(path).resolve()
    if resolved == protected or protected in resolved.parents:
        raise SliceDError(f"{what} {path}: inside {protected}, which Slice D only reads")


def prepare_run(source: Path, out: Path) -> tuple[str, ...]:
    source, out = Path(source), Path(out)
    refuse_inside_slice_c(out, "--out")
    if not source.is_dir():
        raise SliceDError(f"{source}: not a folder")
    names = tuple(sorted(p.name for p in source.iterdir() if p.is_file() and p.name != "runs.jsonl"))
    if out.exists():
        if not out.is_dir():
            raise SliceDError(f"{out}: exists and is not a folder")
        for name in names:
            there = out / name
            if not there.is_file() or there.read_bytes() != (source / name).read_bytes():
                raise SliceDError(f"{there}: exists and differs from {source / name}")
        return names
    out.mkdir(parents=True)
    for name in names:
        shutil.copy2(source / name, out / name)
    return names
