"""One stage of the Slice C chain: a node run through the harness, its input, output and code fingerprint kept as
files, reused only when the input and the node's code are unchanged (D5).

The code fingerprint follows the node's imports: its own sources (NODE_SOURCES) and the shared ones, plus every
`hymnstring` module those files import, directly or not, found by reading their `import` statements. So a change to
a helper a node imports (such as `nodes/cuts.py` for pulse and step) reruns that node. What static imports can't see
(a module loaded by name, data files other than `*.md`, a change outside `hymnstring/`) still needs SLICE_C_VERSION
bumped by hand, or `fresh`.
"""

import ast
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from hymnstring.harness import ContractError, Node, run_node
from hymnstring.llm import LLMError
from hymnstring.slice_b.stages import _canonical, write_json

ROOT = Path(__file__).resolve().parent.parent  # the hymnstring package folder
SLICE_C_VERSION = 1  # bump by hand when a change static imports can't see alters what a node finds, or pass fresh=True
SHARED_SOURCES = ("contracts", "audio", "models.py", "harness.py")
ALWAYS_FRESH = ("round_trip_check", "render")  # `judge`'s stages: always run, so their fingerprint is only recorded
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


def _source_files(source: Path) -> list[Path]:
    """A root's `*.py` and `*.md` files: the file itself, or every one under the folder."""
    if source.is_file():
        return [source] if source.suffix in _CODE else []
    if not source.is_dir():
        return []
    return [p for p in source.rglob("*")
            if p.is_file() and p.suffix in _CODE and "__pycache__" not in p.relative_to(ROOT).parts]


@lru_cache(maxsize=4096)
def _imported(package: tuple[str, ...], source: bytes) -> tuple[tuple[str, ...], ...]:
    """The `hymnstring` modules a file in `package` (parts under ROOT) may import, as parts under ROOT: each
    `import hymnstring.a.b`, and each `from X import y` as X and X.y (y may be a submodule). Relative imports are
    resolved against `package`; anything outside `hymnstring` is left out. A file that doesn't parse imports nothing
    (it is still hashed)."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return ()
    found: list[tuple[str, ...]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = tuple(alias.name.split("."))
                if parts[0] == "hymnstring":
                    found.append(parts[1:])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level - 1 > len(package):
                    continue
                base = package[: len(package) - (node.level - 1)]
                module = base + (tuple(node.module.split(".")) if node.module else ())
            else:
                parts = tuple((node.module or "").split("."))
                if parts[0] != "hymnstring":
                    continue
                module = parts[1:]
            found.append(module)
            found.extend(module + (alias.name,) for alias in node.names if alias.name != "*")
    return tuple(found)


def _module_file(parts: tuple[str, ...]) -> Path | None:
    """The file that defines module `hymnstring.<parts>`: a package's `__init__.py` or a `.py`; None if neither."""
    base = ROOT.joinpath(*parts)
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    if parts and base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    return None


def code_files(name: str) -> list[str]:
    """What the stage's code fingerprint covers, as paths relative to ROOT, sorted: every `*.py` and `*.md` file of
    the node's sources (NODE_SOURCES, or `nodes/<name>` for one of ALWAYS_FRESH) and of SHARED_SOURCES, then every
    `hymnstring` module those files reach through their imports, with the `__init__.py` of each package on the way
    and the `*.md` files (prompts, rules) beside each reached module. `__pycache__` is skipped. Raises ValueError for
    any other stage name."""
    if name in NODE_SOURCES:
        roots = NODE_SOURCES[name]
    elif name in ALWAYS_FRESH:
        roots = (f"nodes/{name}",)
    else:
        raise ValueError(f"stage {name!r} has no code sources: add it to NODE_SOURCES")
    files = {p for source in (*roots, *SHARED_SOURCES) for p in _source_files(ROOT / source)}
    todo = [p for p in files if p.suffix == ".py"]
    seen: set[tuple[str, ...]] = set()  # module names already resolved

    def reach(module: tuple[str, ...]) -> None:
        # importing hymnstring.a.b runs hymnstring/__init__.py, then a/__init__.py, then b
        for depth in range(len(module) + 1):
            if module[:depth] in seen:
                continue
            seen.add(module[:depth])
            found = _module_file(module[:depth])
            if found is not None and found not in files:
                files.add(found)
                todo.append(found)
                files.update(p for p in found.parent.glob("*.md") if p.is_file())

    while todo:
        path = todo.pop()
        package = path.relative_to(ROOT).parent.parts
        reach(package)  # the packages a file sits in run before it
        for module in _imported(package, path.read_bytes()):
            reach(module)
    return sorted(p.relative_to(ROOT).as_posix() for p in files
                  if "__pycache__" not in p.relative_to(ROOT).parts)


def code_fingerprint(name: str) -> str:
    """sha256 over `"slice-c {SLICE_C_VERSION}\\n"`, then each file of `code_files(name)`, in path order, as its path
    relative to ROOT, a NUL and its bytes."""
    digest = hashlib.sha256(f"slice-c {SLICE_C_VERSION}\n".encode("utf-8"))
    for relative in code_files(name):
        digest.update(relative.encode("utf-8") + b"\0" + (ROOT / relative).read_bytes())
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
