"""Fine-tune a small token classifier on the synthetic corpus, pick the checkpoint on val, export int8 ONNX."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForTokenClassification, AutoTokenizer, get_linear_schedule_with_warmup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from admissible_local.l2 import ClueSpan, bio_labels, decode, windows  # noqa: E402
from train.corpus import KINDS  # noqa: E402
from train.metrics import span_prf  # noqa: E402

LABELS = bio_labels(KINDS)
L2I = {lab: i for i, lab in enumerate(LABELS)}


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open()]


def token_tags(offsets: list[tuple[int, int]], spans: list[list]) -> list[int]:
    tags = [0] * len(offsets)
    for a, b, kind in spans:
        first = True
        for t, (s, e) in enumerate(offsets):
            mid = (s + e) / 2
            if s < e and a <= mid < b:
                tags[t] = L2I[("B-" if first else "I-") + kind]
                first = False
    return tags


def featurize(tok, rows: list[dict]) -> list[tuple[list[int], list[int]]]:
    out = []
    for r in rows:
        enc = tok(r["text"], add_special_tokens=False, return_offsets_mapping=True)
        tags = token_tags(enc["offset_mapping"], r["spans"])
        for s, e in windows(len(enc["input_ids"])):
            out.append(([tok.cls_token_id, *enc["input_ids"][s:e], tok.sep_token_id], [-100, *tags[s:e], -100]))
    return out


def batches(items, size, shuffle, rng):
    order = list(range(len(items)))
    if shuffle:
        rng.shuffle(order)
    for i in range(0, len(order), size):
        chunk = [items[j] for j in order[i : i + size]]
        n = max(len(x) for x, _ in chunk)
        ids = torch.zeros(len(chunk), n, dtype=torch.long)
        mask = torch.zeros(len(chunk), n, dtype=torch.long)
        lab = torch.full((len(chunk), n), -100, dtype=torch.long)
        for k, (x, y) in enumerate(chunk):
            ids[k, : len(x)] = torch.tensor(x)
            mask[k, : len(x)] = 1
            lab[k, : len(y)] = torch.tensor(y)
        yield ids, mask, lab


@torch.no_grad()
def predict_probs(model, tok, text: str) -> tuple[list[tuple[int, int]], np.ndarray]:
    enc = tok(text, add_special_tokens=False, return_offsets_mapping=True)
    ids, n = enc["input_ids"], len(enc["input_ids"])
    logits = np.zeros((n, len(LABELS)), dtype=np.float32)
    counts = np.zeros((n, 1), dtype=np.float32)
    for s, e in windows(n):
        x = torch.tensor([[tok.cls_token_id, *ids[s:e], tok.sep_token_id]], device=model.device)
        logits[s:e] += model(input_ids=x, attention_mask=torch.ones_like(x)).logits[0, 1:-1].cpu().numpy()
        counts[s:e] += 1
    logits /= np.maximum(counts, 1)
    z = np.exp(logits - logits.max(1, keepdims=True))
    return enc["offset_mapping"], z / z.sum(1, keepdims=True)


def evaluate(model, tok, rows, thresholds=(0.5,)) -> dict[float, float]:
    model.eval()
    cached = [(r, *predict_probs(model, tok, r["text"])) for r in rows]
    scores = {}
    for th in thresholds:
        gold = [[tuple(s) for s in r["spans"]] for r, _, _ in cached]
        pred = [[(p.start, p.end, p.kind) for p in decode(r["text"], off, pr, LABELS, th)] for r, off, pr in cached]
        scores[th] = span_prf(gold, pred, mode="relaxed")["micro"]["f1"]
    return scores


def export(model, tok, out: Path, threshold: float) -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    out.mkdir(parents=True, exist_ok=True)
    model.cpu().eval()
    x = torch.tensor([[tok.cls_token_id, 100, 200, tok.sep_token_id]])
    fp32 = out / "model.fp32.onnx"
    torch.onnx.export(
        model,
        (x, torch.ones_like(x)),
        str(fp32),
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        opset_version=17,
        dynamo=False,
        dynamic_axes={"input_ids": {0: "b", 1: "t"}, "attention_mask": {0: "b", 1: "t"}, "logits": {0: "b", 1: "t"}},
    )
    quantize_dynamic(str(fp32), str(out / "model.int8.onnx"), weight_type=QuantType.QInt8)
    fp32.unlink()
    tok.backend_tokenizer.save(str(out / "tokenizer.json"))
    (out / "config.json").write_text(
        json.dumps(
            {
                "base_model": model.config._name_or_path,
                "labels": LABELS,
                "threshold": threshold,
                "cls_id": tok.cls_token_id,
                "sep_id": tok.sep_token_id,
                "window": 256,
                "threads": 0,
            },
            indent=2,
        )
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/synthetic")
    ap.add_argument("--base", default="microsoft/deberta-v3-xsmall")
    ap.add_argument("--out", default="models/l2")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()
    torch.manual_seed(0)
    rng = random.Random(0)
    torch.set_num_threads(2)
    data = Path(args.data)
    train, val = load(data / "train.jsonl"), load(data / "val.jsonl")
    if args.limit:
        train, val = train[: args.limit], val[: max(8, args.limit // 10)]
    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForTokenClassification.from_pretrained(
        args.base, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)), label2id=L2I
    ).to(args.device)
    items = featurize(tok, train)
    steps = args.epochs * ((len(items) + args.batch - 1) // args.batch)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    sched = get_linear_schedule_with_warmup(opt, int(0.06 * steps), steps)
    best, best_state, log = -1.0, None, []
    t0 = time.time()
    for epoch in range(args.epochs):
        model.train()
        for k, (ids, mask, lab) in enumerate(batches(items, args.batch, True, rng)):
            ids, mask, lab = ids.to(args.device), mask.to(args.device), lab.to(args.device)
            loss = model(input_ids=ids, attention_mask=mask, labels=lab).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            if k % 50 == 0:
                print(f"epoch {epoch} step {k} loss {loss.item():.4f} {time.time() - t0:.0f}s", flush=True)
        f1 = evaluate(model, tok, val)[0.5]
        log.append({"epoch": epoch, "val_relaxed_f1": f1, "elapsed_s": round(time.time() - t0)})
        print(log[-1], flush=True)
        if f1 > best:
            best, best_state = f1, {k: v.clone() for k, v in model.state_dict().items()}
    model.load_state_dict(best_state)
    sweep = evaluate(model, tok, val, thresholds=(0.3, 0.4, 0.5, 0.6, 0.7))
    threshold = max(sweep, key=sweep.get)
    print("threshold sweep", sweep, "->", threshold, flush=True)
    export(model, tok, Path(args.out), threshold)
    Path(args.out, "train_log.json").write_text(
        json.dumps(
            {
                "epochs": log,
                "threshold_sweep": sweep,
                "threshold": threshold,
                "train_docs": len(train),
                "train_windows": len(items),
                "base": args.base,
                "lr": args.lr,
                "batch": args.batch,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    ClueSpan  # re-exported for callers
    main()
