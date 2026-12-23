"""One chain stage: a node run through the harness, its input and output kept as files, reused when nothing changed (D10)."""

import json
import os
from pathlib import Path

from hymnstring.harness import Node, run_node

# bump by hand when a node changes what it finds, or pass fresh=True. 2: the onset node's soft syllable start
# (2026-12-23); every version-1 folder is stale, and 7500-7519's recorded answers no longer replay on rerun stage files
CHAIN_VERSION = 2


def _canonical(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_json(path: Path, data) -> None:
    """Canonical JSON, written whole: a `.tmp` file, then a rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(_canonical(data), encoding="utf-8")
    os.replace(temporary, path)


def stage(name: str, node: Node, payload: dict, folder: Path, fresh: bool = False) -> dict:
    """`run_stage`'s output, with `version.txt` written once the stage is done."""
    output, _ = run_stage(name, node, payload, folder, fresh)
    mark_version(folder)
    return output


def mark_version(folder: Path) -> None:
    Path(folder).joinpath("version.txt").write_text(f"{CHAIN_VERSION}\n", encoding="utf-8")


def run_stage(name: str, node: Node, payload: dict, folder: Path, fresh: bool = False) -> tuple[dict, bool]:
    """The output, and whether the node ran (False: the output was reused). Does not write `version.txt`: a caller
    running several stages writes it once every one has finished. Runs the node on the payload, or reuses `<name>.out.json` when `<name>.in.json` already holds this very
    payload and the folder's `version.txt` is CHAIN_VERSION. The input is written first; the old output is deleted
    before a run, so a failed run leaves none."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    in_path, out_path, version_path = folder / f"{name}.in.json", folder / f"{name}.out.json", folder / "version.txt"
    wanted = _canonical(payload)
    same_input = in_path.is_file() and in_path.read_text(encoding="utf-8") == wanted
    same_version = version_path.is_file() and version_path.read_text(encoding="utf-8").strip() == str(CHAIN_VERSION)
    if same_input and same_version and out_path.is_file() and not fresh:
        try:
            return json.loads(out_path.read_text(encoding="utf-8")), False
        except json.JSONDecodeError:
            pass
    write_json(in_path, payload)
    out_path.unlink(missing_ok=True)
    output = run_node(node, json.loads(wanted))
    write_json(out_path, output)
    return output, True
