"""The chain: text prep, pronunciation and the renderer through the harness, then the syllable check."""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from hymnstring.contracts import HymnString, HymnText, PreparedText, RenderInput, Sounds
from hymnstring.harness import ContractError, run_node
from hymnstring.nodes import pronunciation, render, text_prep
from hymnstring.slice_a.check import SyllableCheck, check_syllables

STRING_STATUS = "placeholder, not cantor-approved"


def work_dir() -> Path:
    """`HYMNSTRING_WORK`, else `<main checkout>/work` (found from any worktree), else `./work`."""
    given = os.environ.get("HYMNSTRING_WORK")
    if given:
        return Path(given)
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            cwd=Path(__file__).resolve().parent,
        )
    except (OSError, subprocess.CalledProcessError):
        return Path("work")
    common = done.stdout.strip()
    return Path(common).parent / "work" if common else Path("work")


@dataclass(frozen=True)
class SliceResult:
    html_path: Path
    check: SyllableCheck
    files: dict[str, Path]


def _read(path: Path, contract):
    try:
        return contract.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} is not JSON: {error}") from error
    except ValidationError as error:
        raise ValueError(f"{path} is not a valid {contract.__name__}: {error}") from error


def _write(path: Path, data: dict) -> None:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        raise ValueError(f"cannot write {path}: {error}") from error


@contextmanager
def _store(path: Path | None) -> Iterator[None]:
    """Point the pronunciation node at `path` for the call only."""
    chosen = path if path is not None else Path(os.environ.get("HYMNSTRING_LLM_STORE") or work_dir() / "llm")
    before = os.environ.get("HYMNSTRING_LLM_STORE")
    os.environ["HYMNSTRING_LLM_STORE"] = str(chosen)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("HYMNSTRING_LLM_STORE", None)
        else:
            os.environ["HYMNSTRING_LLM_STORE"] = before


def run_slice(hymn_text: Path, string: Path, out_dir: Path, llm_store: Path | None = None) -> SliceResult:
    hymn = _read(hymn_text, HymnText)
    hymn_string = _read(string, HymnString)
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ValueError(f"cannot create {out_dir}: {error}") from error
    files = {name: out_dir / name for name in
             ("hymn_text.json", "prepared.json", "sounds.json", "render_input.json", "page.html", "check.json")}

    _write(files["hymn_text.json"], hymn.model_dump(mode="json"))
    prepared = run_node(text_prep.NODE, hymn.model_dump(mode="json"))
    _write(files["prepared.json"], prepared)
    with _store(llm_store):
        sounds = run_node(pronunciation.NODE, prepared)
    _write(files["sounds.json"], sounds)

    render_input = {
        "string": hymn_string.model_dump(mode="json"),
        "out_path": str(files["page.html"]),
        "report": None,
        "recording": None,
        "syllable_times": None,
    }
    RenderInput.model_validate(render_input)
    _write(files["render_input.json"], render_input)
    page = run_node(render.NODE, render_input)

    html = Path(page["html_path"]).read_text(encoding="utf-8")
    check = check_syllables(html, PreparedText.model_validate(prepared), Sounds.model_validate(sounds))
    _write(files["check.json"], {**check.to_json(), "string_status": STRING_STATUS})
    return SliceResult(Path(page["html_path"]), check, files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.slice_a", description="Text prep, pronunciation and the renderer, then check every syllable.")
    parser.add_argument("--hymn-text", type=Path, required=True, help="a HymnText JSON file")
    parser.add_argument("--string", type=Path, required=True, help="a HymnString JSON file (a placeholder in Slice A)")
    parser.add_argument("--out", type=Path, required=True, help="folder for every stage's file")
    parser.add_argument("--llm-store", type=Path, help="recordings folder; default HYMNSTRING_LLM_STORE, else <work>/llm")
    args = parser.parse_args(argv)

    try:
        result = run_slice(args.hymn_text, args.string, args.out, args.llm_store)
    except (ContractError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    if result.check.ok:
        print(f"ok: {result.check.syllables_checked} syllables checked; page at {result.html_path}")
        return 0
    for problem in result.check.problems:
        print(problem)
    return 1
