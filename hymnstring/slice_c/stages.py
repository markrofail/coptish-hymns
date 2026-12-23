"""One stage of the Slice C chain: a node run through the harness, its input, output and code fingerprint kept as
files, reused only when the input and the node's code are unchanged (D5)."""

import hashlib
import json
import os
from pathlib import Path

from hymnstring.harness import ContractError, Node, run_node
from hymnstring.llm import LLMError
from hymnstring.slice_b.stages import _canonical, write_json

ROOT = Path(__file__).resolve().parent.parent  # the hymnstring package folder
SLICE_C_VERSION = 1  # bump by hand when a change outside a node's sources alters what it finds, or pass fresh=True
SHARED_SOURCES = ("contracts", "audio", "models.py", "harness.py")
NODE_SOURCES: dict[str, tuple[str, ...]] = {
    "text_prep": ("nodes/text_prep", "text"),
    "pronunciation": ("nodes/pronunciation", "pronounce"),
    "separation": ("nodes/separation",),
    "pitch_contour": ("nodes/pitch_contour",),
    "lyric_aligner": ("nodes/lyric_aligner",),
    "note_onsets": ("nodes/note_onsets",),
    "pulse_unit": ("nodes/pulse_unit",),
    "step_size": ("nodes/step_size",),
    "pattern_miner": ("nodes/pattern_miner", "notation"),
}
_CODE = (".py", ".md")


class StageFailed(Exception):
    """A node raised something other than a ContractError or an LLMError. The message names the stage."""

    def __init__(self, stage: str, error: BaseException):
        super().__init__(f"{stage} failed: {type(error).__name__}: {error}")
        self.stage = stage


def _code_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source] if source.suffix in _CODE else []
    if not source.is_dir():
        return []
    return [p for p in source.rglob("*")
            if p.is_file() and p.suffix in _CODE and "__pycache__" not in p.relative_to(ROOT).parts]


def code_fingerprint(name: str) -> str:
    """sha256 over the Slice C version and every `*.py` and `*.md` file of the node's sources and the shared ones,
    each as its path relative to ROOT, a NUL and its bytes, in path order. A stage not in NODE_SOURCES (the
    round trip and the renderer) counts `nodes/<name>`."""
    sources = (*NODE_SOURCES.get(name, (f"nodes/{name}",)), *SHARED_SOURCES)
    files = {p.relative_to(ROOT).as_posix(): p for source in sources for p in _code_files(ROOT / source)}
    digest = hashlib.sha256(f"slice-c {SLICE_C_VERSION}\n".encode("utf-8"))
    for relative in sorted(files):
        digest.update(relative.encode("utf-8") + b"\0" + files[relative].read_bytes())
    return digest.hexdigest()


def audio_digest(path: Path) -> str:
    """sha256 of the file, read in chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _write_text(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def run_stage(name: str, node: Node, payload: dict, folder: Path, *, fresh: bool = False) -> tuple[dict, bool]:
    """The output, and whether the node ran (False: reused). Reused only when `<name>.in.json` holds this very
    payload, `<name>.code.txt` is the node's code fingerprint, `<name>.out.json` parses, and not `fresh`.
    Otherwise: the input is written, the old output and code file deleted, the node run, then the output written
    and last the code file, so a failed run leaves nothing to reuse. A ContractError or an LLMError passes
    through unchanged; anything else the node raises becomes StageFailed."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    in_path, out_path = folder / f"{name}.in.json", folder / f"{name}.out.json"
    code_path = folder / f"{name}.code.txt"
    wanted = _canonical(payload)
    code = code_fingerprint(name)
    if not fresh and in_path.is_file() and code_path.is_file() and out_path.is_file():
        if (in_path.read_text(encoding="utf-8") == wanted
                and code_path.read_text(encoding="utf-8").strip() == code):
            try:
                return json.loads(out_path.read_text(encoding="utf-8")), False
            except json.JSONDecodeError:
                pass
    write_json(in_path, payload)
    out_path.unlink(missing_ok=True)
    code_path.unlink(missing_ok=True)
    try:
        output = run_node(node, json.loads(wanted))
    except (ContractError, LLMError):
        raise
    except Exception as error:
        raise StageFailed(name, error) from error
    write_json(out_path, output)
    _write_text(code_path, code + "\n")
    return output, True
