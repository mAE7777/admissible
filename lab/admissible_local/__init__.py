"""On-device attacker tiers for admissible: L2 clue detector and L3 roster linkage attacker.

Weights load from the directory in ADMISSIBLE_MODEL_DIR (see `python -m admissible_local.fetch`).
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path

from .l2 import ClueDetector, ClueSpan
from .l3 import LinkageAttacker, LinkageResult

__all__ = ["ClueSpan", "LinkageResult", "detect_clues", "rank_roster"]


def model_dir() -> Path:
    raw = os.environ.get("ADMISSIBLE_MODEL_DIR")
    if not raw:
        raise RuntimeError(
            "set ADMISSIBLE_MODEL_DIR to a directory holding l2/ and l3/ "
            "(download with: python -m admissible_local.fetch DIR)"
        )
    return Path(raw).expanduser()


@cache
def _detector(path: Path) -> ClueDetector:
    return ClueDetector.load(path)


@cache
def _attacker(path: Path) -> LinkageAttacker:
    return LinkageAttacker.load(path)


def detect_clues(text: str) -> list[ClueSpan]:
    """Quasi-identifying spans in a surrogated document, as code-point offsets with a kind and a score."""
    return _detector(model_dir())(text)


def rank_roster(text: str, roster: Sequence[Mapping[str, object]]) -> LinkageResult:
    """Rank roster records by how likely each is the person the document describes."""
    return _attacker(model_dir())(text, roster)
