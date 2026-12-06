"""L3: train the LoRA option scorer and write per-example rankings for every method.

python train/l3_run.py train --n 600
python train/l3_run.py rank --method lora --split test_family
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from admissible_local.l3 import (  # noqa: E402
    LinkageAttacker,
    build_prompt,
    candidate_id,
    letter_ids,
    overlap_scores,
    retrieval_scores,
)
from train.l3_artifacts import ADAPTER_BY_METHOD, adapter_path, adapter_sha256  # noqa: E402

MODELS = Path("models")
TOP_K = 8


def load(split: str) -> list[dict]:
    if split.startswith("real"):
        real = json.loads(Path("data/real.json").read_text())["R3"]
        key = "closed_world" if split == "real_closed" else "population"
        return [
            {
                "id": r["id"],
                "text": r["text"] if split == "real_closed" else r["population_text"],
                "subject_id": r["subject_id"],
                "anonymity_set": [r["subject_id"]],
                "roster": r[key],
                "gpt56_rank": r["gpt56_rank"],
            }
            for r in real
        ]
    return [json.loads(line) for line in Path(f"data/synthetic/{split}.jsonl").open()]


def write_config(adapter: bool, epsilon: float) -> None:
    (MODELS / "l3" / "config.json").write_text(
        json.dumps(
            {
                "base_model": "Qwen/Qwen2.5-0.5B-Instruct",
                "embedder": "BAAI/bge-small-en-v1.5",
                "top_k": TOP_K,
                "epsilon": epsilon,
                "adapter": adapter,
            },
            indent=2,
        )
    )


def estimate_epsilon(attacker: LinkageAttacker, rows: list[dict]) -> float:
    miss = 0
    for r in rows:
        retr = retrieval_scores(r["text"], r["roster"], attacker.embedder)
        head = set(np.argsort(-retr, kind="stable")[:TOP_K])
        miss += not any(candidate_id(c, i) == r["subject_id"] for i, c in enumerate(r["roster"]) if i in head)
    return max(0.01, miss / len(rows))


def train(args) -> None:
    from peft import LoraConfig, get_peft_model

    torch.manual_seed(0)
    torch.set_num_threads(2)
    rng = random.Random(0)
    write_config(False, 0.05)
    att = LinkageAttacker.load(MODELS, use_adapter=False)
    rows = load("train")
    rng.shuffle(rows)
    rows = rows[: args.n] * args.epochs
    cuda = args.device.startswith("cuda")
    model = get_peft_model(
        att.model.to(args.device),
        LoraConfig(
            r=16,
            lora_alpha=32,
            lora_dropout=0.05,
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
        ),
    )
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr)
    scaler = torch.amp.GradScaler(enabled=cuda)
    model.train()
    t0, losses = time.time(), []
    for step, r in enumerate(rows):
        retr = retrieval_scores(r["text"], r["roster"], att.embedder)
        head = list(np.argsort(-retr, kind="stable")[:TOP_K])
        subj = next(i for i, c in enumerate(r["roster"]) if candidate_id(c, i) == r["subject_id"])
        if subj not in head:
            head[-1] = subj
        if args.order == "shuffle":
            rng.shuffle(head)
        options = [r["roster"][i] for i in head]
        ids = att.tokenizer(build_prompt(att.tokenizer, r["text"], options), return_tensors="pt").to(args.device)
        with torch.autocast("cuda", dtype=torch.float16, enabled=cuda):
            logits = model(**ids).logits[0, -1, letter_ids(att.tokenizer, len(options))].float()
        target = torch.tensor([head.index(subj)], device=args.device)
        loss = torch.nn.functional.cross_entropy(logits[None], target) / args.accum
        scaler.scale(loss).backward()
        losses.append(loss.item() * args.accum)
        if (step + 1) % args.accum == 0:
            scaler.step(opt)
            scaler.update()
            opt.zero_grad()
        if step % 20 == 0:
            print(f"step {step} loss(avg20) {np.mean(losses[-20:]):.3f} {time.time() - t0:.0f}s", flush=True)
    method = "lora-shuffled" if args.order == "shuffle" else "lora"
    model.save_pretrained(adapter_path(MODELS, method), safe_serialization=True)
    Path("runs").mkdir(exist_ok=True)
    Path(f"runs/l3_{method}_train_log.json").write_text(
        json.dumps(
            {
                "n": args.n,
                "epochs": args.epochs,
                "device": args.device,
                "lr": args.lr,
                "accum": args.accum,
                "order": args.order,
                "r": 16,
                "alpha": 32,
                "losses": losses,
                "elapsed_s": round(time.time() - t0),
            }
        )
    )


def docfree_scores(roster: list[dict]) -> np.ndarray:
    """Leakage probe that never reads the document: how many field values a record shares with the rest."""
    fields = [{(k, str(v)) for k, v in rec.items() if k not in ("id", "profile")} for rec in roster]
    fields = [f or {("p", x.strip()) for x in rec.get("profile", "").split(";")} for f, rec in zip(fields, roster)]
    return np.array([sum(len(f & g) for g in fields) - len(f) for f in fields], dtype=float)


def rank(args) -> None:
    torch.set_num_threads(2)
    rows = load(args.split)
    if args.limit:
        rows = rows[: args.limit]
    att = None
    adapter = adapter_path(MODELS, args.method) if args.method in ADAPTER_BY_METHOD else None
    digest = adapter_sha256(adapter) if adapter is not None else None
    if args.method in ("retrieval", "zeroshot", *ADAPTER_BY_METHOD):
        att = LinkageAttacker.load(
            MODELS, use_adapter=adapter is not None, device=args.device, adapter_dir=adapter,
        )
    out = Path("runs") / f"l3_{args.method}_{args.split}.jsonl"
    out.parent.mkdir(exist_ok=True)
    with out.open("w") as f:
        for r in rows:
            t = time.perf_counter()
            ids = [candidate_id(c, i) for i, c in enumerate(r["roster"])]
            if args.method == "overlap":
                s = overlap_scores(r["text"], r["roster"])
                p = np.exp(s - s.max())
                p /= p.sum()
                ranked = [(ids[i], float(p[i])) for i in np.argsort(-s, kind="stable")]
            elif args.method == "docfree":
                s = docfree_scores(r["roster"])
                p = np.exp(s - s.max())
                p /= p.sum()
                ranked = [(ids[i], float(p[i])) for i in np.argsort(-s, kind="stable")]
            elif args.method == "retrieval":
                s = retrieval_scores(r["text"], r["roster"], att.embedder)
                p = np.exp(s - s.max())
                p /= p.sum()
                ranked = [(ids[i], float(p[i])) for i in np.argsort(-s, kind="stable")]
            else:
                ranked = att(r["text"], r["roster"]).ranked
            f.write(
                json.dumps(
                    {
                        "id": r["id"],
                        "subject_id": r["subject_id"],
                        "anonymity_set": r["anonymity_set"],
                        "n": len(ids),
                        "ranked": ranked,
                        "latency_s": time.perf_counter() - t,
                        **({"adapter_sha256": digest} if digest is not None else {}),
                        **({"gpt56_rank": r["gpt56_rank"]} if "gpt56_rank" in r else {}),
                    }
                )
                + "\n"
            )
            f.flush()
    print("wrote", out)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--n", type=int, default=600)
    t.add_argument("--lr", type=float, default=2e-4)
    t.add_argument("--accum", type=int, default=4)
    t.add_argument("--epochs", type=int, default=1)
    t.add_argument("--device", default="cpu")
    t.add_argument("--order", choices=["retrieval", "shuffle"], default="retrieval")
    e = sub.add_parser("epsilon")
    e.add_argument("--adapter", action="store_true")
    r = sub.add_parser("rank")
    r.add_argument(
        "--method", choices=["overlap", "docfree", "retrieval", "zeroshot", "lora", "lora-shuffled"], required=True,
    )
    r.add_argument("--split", required=True)
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--device", default="cpu")
    args = ap.parse_args()
    if args.cmd == "train":
        train(args)
    elif args.cmd == "epsilon":
        write_config(args.adapter, 0.05)
        eps = estimate_epsilon(LinkageAttacker.load(MODELS, use_adapter=False), load("val"))
        write_config(args.adapter, eps)
        print("epsilon", eps)
    else:
        rank(args)


if __name__ == "__main__":
    main()
