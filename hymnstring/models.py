"""Model weights kept in a cache outside the repo: python -m hymnstring.models."""

import argparse
import hashlib
import http.client
import os
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path


class ModelError(Exception):
    """Weights are missing, damaged or could not be fetched."""


@dataclass(frozen=True)
class Weights:
    name: str
    relative_path: str
    url: str
    size: int
    sha256: str
    licence: str


RMVPE = Weights(
    "rmvpe",
    "rmvpe/rmvpe.onnx",
    "https://huggingface.co/Scicom-intl/rmvpe-onnx/resolve/"
    "df25b8a1296f183d0bd8ddabeb616f0dcbf26d54/rmvpe.onnx",
    185845903,
    "648e1a7bf3795f39498841d35c2a100ab4997c045e7d5ed555b02aef0f3dfa32",
    "MIT: RVC-Project rmvpe.pt, from Dream-High/RMVPE (Apache-2.0); ONNX export by Scicom-intl",
)

MMS_FA = Weights(
    "mms_fa",
    "mms_fa/model.onnx",
    "https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/"
    "2100fb247d8e43962eef24491597fbeb8b469531/onnx/model.onnx",
    1262529881,
    "429e5d05c62acc8a9264db874a1b131e359fc626e40c253ac7b1fe52b11149b4",
    "CC-BY-NC 4.0 (non-commercial only): Meta's MMS-300M forced-alignment model (torchaudio MMS_FA), "
    "converted by MahmoudAshraf, ONNX export by onnx-community",
)

KNOWN = {"rmvpe": RMVPE, "mms_fa": MMS_FA}

_CHUNK = 1 << 20


def models_root() -> Path:
    override = os.environ.get("HYMNSTRING_MODELS")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "hymnstring" / "models"


def _target(weights: Weights) -> Path:
    return models_root() / weights.relative_path


def weights_path(weights: Weights) -> Path:
    """The cached file if it is there at the right size. Never hashes or downloads."""
    path = _target(weights)
    try:
        ok = path.is_file() and path.stat().st_size == weights.size
    except OSError:
        ok = False
    if not ok:
        raise ModelError(
            f"{weights.name} weights missing or incomplete at {path}; "
            f"fetch them with: python -m hymnstring.models fetch {weights.name}"
        )
    return path


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def verify(weights: Weights) -> Path:
    """Hash the cached file and raise ModelError unless it matches."""
    path = weights_path(weights)
    try:
        found = _hash_file(path)
    except OSError as error:
        raise ModelError(f"{weights.name} weights at {path} cannot be read: {error}") from error
    if found != weights.sha256:
        raise ModelError(
            f"{weights.name} weights at {path} are damaged: SHA-256 is {found}, "
            f"expected {weights.sha256}; fetch them again with: "
            f"python -m hymnstring.models fetch {weights.name}"
        )
    return path


def fetch(weights: Weights) -> Path:
    """Download the weights unless a verified copy is already cached."""
    path = _target(weights)
    try:
        return verify(weights)
    except ModelError:
        pass
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(weights.url, headers={"User-Agent": "hymnstring (model fetch)"})
        digest = hashlib.sha256()
        total = 0
        print(f"fetching {weights.name} ({weights.size / 1e6:.0f} MB) from {weights.url}", file=sys.stderr)
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".part")
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(request, timeout=60) as response:
            while chunk := response.read(_CHUNK):
                out.write(chunk)
                digest.update(chunk)
                total += len(chunk)
        if total != weights.size:
            raise ModelError(f"got {total} bytes, expected {weights.size}")
        if digest.hexdigest() != weights.sha256:
            raise ModelError(f"SHA-256 is {digest.hexdigest()}, expected {weights.sha256}")
        os.replace(temporary, path)
        temporary = None
        return path
    except (OSError, ValueError, http.client.HTTPException, ModelError) as error:
        raise ModelError(f"cannot fetch {weights.name} weights from {weights.url}: {error}") from error
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hymnstring.models", description=__doc__)
    parser.add_argument("command", choices=["fetch", "check"])
    parser.add_argument("name")
    args = parser.parse_args(argv)
    weights = KNOWN.get(args.name)
    if weights is None:
        print(f"unknown model {args.name!r}; known: {', '.join(sorted(KNOWN))}", file=sys.stderr)
        return 2
    try:
        path = fetch(weights) if args.command == "fetch" else verify(weights)
    except ModelError as error:
        print(error, file=sys.stderr)
        return 2
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
