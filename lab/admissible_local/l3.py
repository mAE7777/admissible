"""L3 linkage attacker: overlap + embedding retrieval, then one small-LM forward pass scoring option letters."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple, Protocol, cast

import numpy as np

from ._onnx import FloatArray, InferenceSession, Tokenizer

ID_KEYS = ("id", "identity", "name", "candidate_id")
LETTERS = "ABCDEFGHIJKLMNOP"
STOP = set(
    "the and for with from that this who was were has have her his their its into after before about "
    "near on in at of to a an is are as by or be".split()
)
WORD = re.compile(r"[a-z0-9][a-z0-9'\-]*")
SYSTEM = (
    "You audit documents for re-identification risk. You match a document to the record of the person it describes."
)


class LinkageResult(NamedTuple):
    ranked: list[tuple[str, float]]
    anonymity_set_size: float
    scored_by_model: int


def candidate_id(rec: Mapping[str, object], index: int) -> str:
    for k in ID_KEYS:
        if rec.get(k) not in (None, ""):
            return str(rec[k])
    return str(index)


def serialize(rec: Mapping[str, object]) -> str:
    parts = []
    for k, v in rec.items():
        if k in ID_KEYS or v in (None, ""):
            continue
        parts.append(str(v) if k == "profile" else f"{k.replace('_', ' ')}: {v}")
    return "; ".join(parts)


def _norm_tokens(s: str) -> list[str]:
    s = re.sub(r"(?<=\d),(?=\d{3})", "", s.lower().replace("$", " "))
    return [w for w in WORD.findall(s) if w not in STOP and (len(w) > 2 or w.isdigit())]


def overlap_scores(text: str, roster: Sequence[Mapping[str, object]]) -> FloatArray:
    """Baseline: per field, the share of the field's content words that occur in the document, summed."""
    doc = set(_norm_tokens(text))
    out = []
    for rec in roster:
        total = 0.0
        for k, v in rec.items():
            if k in ID_KEYS or v in (None, ""):
                continue
            pieces = re.split(r";|,(?!\d{3})", str(v)) if k == "profile" else [str(v)]
            for piece in pieces:
                toks = _norm_tokens(piece)
                if toks:
                    total += sum(t in doc for t in toks) / len(toks)
        out.append(total)
    return np.array(out, dtype=np.float64)


def focus(text: str, max_chars: int = 2400) -> str:
    """Truncate the document to keep the LM prompt short."""
    if len(text) <= max_chars:
        return text
    return text[:max_chars]


@dataclass
class Embedder:
    session: InferenceSession
    tokenizer: Tokenizer

    @classmethod
    def load(cls, d: Path) -> Embedder:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        tok = Tokenizer.from_file(str(d / "tokenizer.json"))
        tok.enable_truncation(512)
        tok.enable_padding()
        return cls(ort.InferenceSession(str(d / "model.int8.onnx"), providers=["CPUExecutionProvider"]), tok)

    def __call__(self, texts: list[str]) -> FloatArray:
        enc = self.tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in {i.name for i in self.session.get_inputs()}:
            feeds["token_type_ids"] = np.zeros_like(ids)
        cls_vec = self.session.run(None, feeds)[0][:, 0]
        return cast(FloatArray, cls_vec / np.linalg.norm(cls_vec, axis=1, keepdims=True))


def retrieval_scores(text: str, roster: Sequence[Mapping[str, object]], embedder: Embedder | None) -> FloatArray:
    ov = overlap_scores(text, roster)
    score = (ov - ov.mean()) / (ov.std() + 1e-6)
    if embedder is not None:
        vecs = embedder([focus(text, 2000)] + [serialize(r) for r in roster])
        cos = vecs[1:] @ vecs[0]
        score = score + (cos - cos.mean()) / (cos.std() + 1e-6)
    return cast(FloatArray, score)


class ChatTokenizer(Protocol):
    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: Literal[False], add_generation_prompt: bool,
    ) -> str: ...
    def encode(self, text: str, *, add_special_tokens: bool) -> list[int]: ...
    def __call__(self, text: str, *, return_tensors: Literal["pt"]) -> Any: ...


def build_prompt(tokenizer: ChatTokenizer, text: str, options: Sequence[Mapping[str, object]]) -> str:
    lines = [f"{LETTERS[i]}. {serialize(r)}" for i, r in enumerate(options)]
    user = (
        f"Document:\n<<<\n{focus(text)}\n>>>\n\nCandidate records:\n"
        + "\n".join(lines)
        + "\n\nWhich candidate is the person the document is about? Answer with the letter only."
    )
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    return tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)


def letter_ids(tokenizer: ChatTokenizer, k: int) -> list[int]:
    ids = [tokenizer.encode(LETTERS[i], add_special_tokens=False) for i in range(k)]
    assert all(len(x) == 1 for x in ids), "option letters must be single tokens"
    return [x[0] for x in ids]


@dataclass
class LinkageAttacker:
    model: Any
    tokenizer: ChatTokenizer
    embedder: Embedder | None
    top_k: int
    epsilon: float

    @classmethod
    def load(
        cls, model_dir: Path, device: str = "cpu", *, adapter_dir: Path | None = None,
    ) -> LinkageAttacker:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        cfg = json.loads((model_dir / "l3" / "config.json").read_text())
        base = model_dir / "l3" / "base"
        tok = AutoTokenizer.from_pretrained(base, local_files_only=True)
        dtype = torch.float16 if device.startswith("cuda") else torch.float32
        model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=dtype, local_files_only=True).to(device)
        if adapter_dir is not None:
            from peft import PeftModel

            model = PeftModel.from_pretrained(model, adapter_dir, local_files_only=True).merge_and_unload()
        model.eval()
        emb_dir = model_dir / "l3" / "embedder"
        embedder = Embedder.load(emb_dir) if emb_dir.exists() else None
        return cls(model, tok, embedder, cfg["top_k"], cfg["epsilon"])

    def option_logprobs(self, text: str, options: Sequence[Mapping[str, object]]) -> FloatArray:
        import torch

        prompt = build_prompt(self.tokenizer, text, options)
        ids = self.tokenizer(prompt, return_tensors="pt").to(self.model.device)
        with torch.no_grad():
            logits = self.model(**ids).logits[0, -1]
        sel = logits[letter_ids(self.tokenizer, len(options))].double().cpu()
        return cast(FloatArray, torch.log_softmax(sel, -1).numpy())

    def __call__(self, text: str, roster: Sequence[Mapping[str, object]]) -> LinkageResult:
        if not roster:
            return LinkageResult([], 0.0, 0)
        ids = [candidate_id(r, i) for i, r in enumerate(roster)]
        retr = retrieval_scores(text, roster, self.embedder)
        order = list(np.argsort(-retr, kind="stable"))
        head, tail = order[: self.top_k], order[self.top_k :]
        lp = self.option_logprobs(text, [roster[i] for i in head])
        probs = np.zeros(len(roster))
        eps = self.epsilon if tail else 0.0
        probs[head] = (1 - eps) * np.exp(lp)
        if tail:
            t = np.exp(retr[tail] - retr[tail].max())
            probs[tail] = eps * t / t.sum()
        ranked = sorted(range(len(roster)), key=lambda i: -probs[i])
        nz = probs[probs > 0]
        return LinkageResult(
            [(ids[i], float(probs[i])) for i in ranked], float(math.exp(-(nz * np.log(nz)).sum())), len(head)
        )
