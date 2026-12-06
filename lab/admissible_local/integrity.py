from __future__ import annotations

import hashlib
import json
import stat
from functools import cache
from pathlib import Path

from . import model_dir
from .fetch import ASSETS

RELEASE = "models-v0.1"
FILE_MANIFEST = "MODEL_FILES_V0_1.json"


@cache
def _manifest() -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    root = Path(__file__).parent
    return (
        json.loads((root / FILE_MANIFEST).read_text()),
        json.loads((root / "SHA256SUMS.json").read_text()),
    )


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def verified_model_version(tier: str) -> str:
    manifests, archives = _manifest()
    expected = manifests[tier]
    root = model_dir().resolve()
    model = root / tier
    if model.is_symlink() or not model.is_dir():
        raise ValueError("Model directory is incomplete or not a regular directory.")
    entries = model.rglob("*")
    files = set()
    for path in entries:
        metadata = path.lstat()
        if stat.S_ISDIR(metadata.st_mode):
            if not any(relative.startswith(path.relative_to(root).as_posix() + "/") for relative in expected):
                raise ValueError("Unexpected model directory.")
            continue
        relative = path.relative_to(root).as_posix()
        if not stat.S_ISREG(metadata.st_mode) or relative not in expected:
            raise ValueError("Unexpected model file.")
        if _digest(path) != expected[relative]:
            raise ValueError("Model file checksum mismatch.")
        files.add(relative)
    if files != expected.keys():
        raise ValueError("Model directory is incomplete or not a regular directory.")
    return f"{RELEASE}/sha256:{archives[ASSETS[tier]]}"
