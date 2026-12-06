"""L2 clue detector: token classifier over surrogated text, decoded to code-point spans."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ._onnx import FloatArray, InferenceSession, Tokenizer

WINDOW = 256
STRIDE = 192


class ClueSpan(NamedTuple):
    start: int
    end: int
    kind: str
    score: float


def bio_labels(kinds: tuple[str, ...]) -> list[str]:
    return ["O"] + [f"{p}-{k}" for k in kinds for p in ("B", "I")]


def windows(n_tokens: int, size: int = WINDOW - 2, stride: int = STRIDE) -> list[tuple[int, int]]:
    """Token windows (start, end) over content tokens, leaving room for [CLS] and [SEP]."""
    if n_tokens <= size:
        return [(0, n_tokens)]
    out, s = [], 0
    while True:
        e = min(s + size, n_tokens)
        out.append((s, e))
        if e == n_tokens:
            return out
        s += stride


def decode(
    text: str, offsets: list[tuple[int, int]], probs: FloatArray, labels: list[str], threshold: float = 0.5
) -> list[ClueSpan]:
    """Merge token-level BIO probabilities into spans; score is the mean kind probability."""
    kinds = sorted({lab[2:] for lab in labels if lab != "O"})
    kind_prob = {k: probs[:, [i for i, lab in enumerate(labels) if lab[2:] == k]].sum(1) for k in kinds}
    best = probs.argmax(1)
    type PendingSpan = tuple[int, int, str, list[float]]
    spans: list[PendingSpan] = []
    cur: PendingSpan | None = None
    for t, (a, b) in enumerate(offsets):
        if a == b:
            continue
        lab = labels[best[t]]
        kind = lab[2:] if lab != "O" and kind_prob[lab[2:]][t] >= threshold else None
        if kind and cur is not None and kind == cur[2] and lab.startswith("I-") and text[cur[1] : a].strip() == "":
            cur[3].append(kind_prob[kind][t])
            cur = (cur[0], b, kind, cur[3])
            continue
        if cur:
            spans.append(cur)
        cur = (a, b, kind, [kind_prob[kind][t]]) if kind else None
    if cur:
        spans.append(cur)
    out = []
    for a, b, k, ps in spans:
        while a < b and text[a].isspace():
            a += 1
        while b > a and (text[b - 1].isspace() or text[b - 1] in ".,;:"):
            b -= 1
        if b > a:
            out.append(ClueSpan(a, b, k, float(np.mean(ps))))
    return out


@dataclass
class ClueDetector:
    session: InferenceSession
    tokenizer: Tokenizer
    labels: list[str]
    threshold: float
    cls_id: int
    sep_id: int

    @classmethod
    def load(cls, model_dir: Path) -> ClueDetector:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        meta = json.loads((model_dir / "l2" / "config.json").read_text())
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = meta.get("threads", 0)
        session = ort.InferenceSession(
            str(model_dir / "l2" / "model.int8.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        tok = Tokenizer.from_file(str(model_dir / "l2" / "tokenizer.json"))
        tok.no_truncation()
        tok.no_padding()
        return cls(session, tok, meta["labels"], meta["threshold"], meta["cls_id"], meta["sep_id"])

    def token_probs(self, text: str) -> tuple[list[tuple[int, int]], FloatArray]:
        enc = self.tokenizer.encode(text, add_special_tokens=False)
        ids, offsets = enc.ids, enc.offsets
        n = len(ids)
        logits = np.zeros((n, len(self.labels)), dtype=np.float32)
        counts = np.zeros((n, 1), dtype=np.float32)
        for s, e in windows(n):
            x = np.array([[self.cls_id, *ids[s:e], self.sep_id]], dtype=np.int64)
            out = self.session.run(None, {"input_ids": x, "attention_mask": np.ones_like(x)})[0][0, 1:-1]
            logits[s:e] += out
            counts[s:e] += 1
        logits /= np.maximum(counts, 1)
        z = np.exp(logits - logits.max(1, keepdims=True))
        return offsets, z / z.sum(1, keepdims=True)

    def __call__(self, text: str) -> list[ClueSpan]:
        if not text.strip():
            return []
        offsets, probs = self.token_probs(text)
        return decode(text, offsets, probs, self.labels, self.threshold)
