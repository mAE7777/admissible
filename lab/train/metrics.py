"""Span matching, proportions and bootstrap intervals shared by training and evaluation."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence

Span = tuple[int, int, str]


def match(
    gold: Sequence[Span], pred: Sequence[Span], mode: str
) -> tuple[list[tuple[Span, bool]], list[tuple[Span, bool]]]:
    """Greedy one-to-one matching. mode: exact | relaxed (same kind, overlap) | any (overlap, any kind)."""
    used: set[int] = set()
    pred_hit = []
    for p in pred:
        hit = False
        for i, g in enumerate(gold):
            if i in used:
                continue
            if mode == "exact":
                ok = p == g
            else:
                ok = p[0] < g[1] and g[0] < p[1] and (mode == "any" or p[2] == g[2])
            if ok:
                used.add(i)
                hit = True
                break
        pred_hit.append((p, hit))
    return [(g, i in used) for i, g in enumerate(gold)], pred_hit


def prf(tp_p: int, n_p: int, tp_g: int, n_g: int) -> dict[str, float]:
    p = tp_p / n_p if n_p else 0.0
    r = tp_g / n_g if n_g else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0, "n_gold": n_g, "n_pred": n_p}


def span_counts(gold_docs, pred_docs, mode):
    counts: dict[str, list[int]] = {}
    for gold, pred in zip(gold_docs, pred_docs, strict=True):
        g_hits, p_hits = match(gold, pred, mode)
        for s, hit in g_hits:
            for key in ("micro", s[2]):
                c = counts.setdefault(key, [0, 0, 0, 0])
                c[2] += hit
                c[3] += 1
        for s, hit in p_hits:
            for key in ("micro", s[2]):
                c = counts.setdefault(key, [0, 0, 0, 0])
                c[0] += hit
                c[1] += 1
    return counts


def span_prf(gold_docs, pred_docs, mode: str = "relaxed") -> dict[str, dict[str, float]]:
    counts = span_counts(gold_docs, pred_docs, mode)
    counts.setdefault("micro", [0, 0, 0, 0])
    return {k: prf(*v) for k, v in counts.items()}


def bootstrap(n: int, stat: Callable[[list[int]], float], reps: int = 1000, seed: int = 0) -> tuple[float, float]:
    rng = random.Random(seed)
    vals = sorted(stat([rng.randrange(n) for _ in range(n)]) for _ in range(reps))
    return vals[int(0.025 * reps)], vals[int(0.975 * reps) - 1]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)
