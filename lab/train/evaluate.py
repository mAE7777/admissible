"""Compute every pre-registered metric from models/ and runs/, write runs/metrics.json and runs/tables.md.

python train/evaluate.py            # all metrics (runs the L2 detectors, reads L3 rankings from runs/)
python train/evaluate.py bench l2   # fresh-process latency and peak RAM for one tier
"""

from __future__ import annotations

import json
import math
import re
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from admissible_local.l2 import ClueDetector  # noqa: E402
from admissible_local.l3 import LinkageAttacker  # noqa: E402
from train.corpus import DOMAINS, KINDS  # noqa: E402
from train.l3_artifacts import ADAPTER_BY_METHOD, RELEASE_METHOD, adapter_path, adapter_sha256  # noqa: E402
from train.metrics import bootstrap, span_counts, span_prf, wilson  # noqa: E402

MODELS, RUNS = Path("models"), Path("runs")
TESTS = ("test_family", "test_domain")
RULES = [
    (
        "DATE",
        r"\b(?:\d{1,2} )?(?:January|February|March|April|May|June|July|August|September|October|November|"
        r"December)(?: \d{1,2},?)? \d{4}\b|\b\d{4}-\d{2}-\d{2}\b|\b(?:spring|summer|autumn|fall|winter) (?:of )?\d{4}\b",
    ),
    ("AMOUNT", r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|thousand|k))?"),
    ("RANK", r"\b(?:the )?(?:first|only|sole|youngest|oldest|last|longest-serving|\d+(?:st|nd|rd|th))\b[^.;\n]{0,60}"),
    ("AWARD", r"\b(?:[A-Z][\w'\-]+ )+(?:Award|Prize|Medal|Fellowship|Scholarship|Cup)\b(?: for [^.;,\n]{0,40})?"),
    ("PLACE", r"\b(?:in|at|from|near) ((?:[A-Z][a-z]+ ?){1,3})"),
]


def rule_spans(text: str) -> list[tuple[int, int, str]]:
    """Baseline detector; later rules never overlap an earlier rule's span."""
    out: list[tuple[int, int, str]] = []
    for kind, pat in RULES:
        for m in re.finditer(pat, text):
            a, b = m.span(1) if m.groups() else m.span()
            if not any(a < y and x < b for x, y, _ in out):
                out.append((a, b, kind))
    return sorted(out)


def load(split: str) -> list[dict]:
    return [json.loads(line) for line in (Path("data/synthetic") / f"{split}.jsonl").open()]


def ci_f1(gold, pred, mode="relaxed", key="micro"):
    def stat(idx):
        c = span_counts([gold[i] for i in idx], [pred[i] for i in idx], mode).get(key, [0, 0, 0, 0])
        p = c[0] / c[1] if c[1] else 0.0
        r = c[2] / c[3] if c[3] else 0.0
        return 2 * p * r / (p + r) if p + r else 0.0

    return bootstrap(len(gold), stat)


def locate(text: str, phrase: str) -> tuple[int, int] | None:
    i = text.find(phrase)
    return (i, i + len(phrase)) if i >= 0 else None


def sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in re.finditer(r"(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bMrs\.)(?<!\bSt\.)(?<=[.!?])\s+|\n+", text):
        if m.start() > start:
            out.append((start, m.start()))
        start = m.end()
    if start < len(text):
        out.append((start, len(text)))
    return out


def overlaps(a: int, b: int, spans) -> bool:
    return any(s[0] < b and a < s[1] for s in spans)


def sentence_fp(rows: list[dict], preds: list[list]) -> dict:
    """False-positive rates on sentences that hold no gold clue: boilerplate (known by construction) and all."""
    boiler = [0, 0]
    nonclue = [0, 0]
    for r, pred in zip(rows, preds, strict=True):
        known = {b.strip() for b in DOMAINS[r["domain"]]["boiler"]}
        for a, b in sentences(r["text"]):
            if overlaps(a, b, r["spans"]):
                continue
            hit = overlaps(a, b, pred)
            nonclue[0] += hit
            nonclue[1] += 1
            if r["text"][a:b].strip() in known:
                boiler[0] += hit
                boiler[1] += 1
    return {
        "boilerplate_fp": boiler[0] / boiler[1],
        "boilerplate_fp_ci": wilson(*boiler),
        "n_boilerplate": boiler[1],
        "nonclue_fp": nonclue[0] / nonclue[1],
        "nonclue_fp_ci": wilson(*nonclue),
        "n_nonclue": nonclue[1],
    }


def l2_metrics(detect) -> dict:
    res: dict = {}
    for split in TESTS:
        rows = load(split)
        gold = [[tuple(s) for s in r["spans"]] for r in rows]
        pred = [[(s[0], s[1], s[2]) for s in detect(r["text"])] for r in rows]
        res[split] = {
            "n_docs": len(rows),
            "relaxed": span_prf(gold, pred, "relaxed"),
            "exact": span_prf(gold, pred, "exact"),
            "any_kind": span_prf(gold, pred, "any")["micro"],
            "relaxed_f1_ci": ci_f1(gold, pred, "relaxed"),
            "exact_f1_ci": ci_f1(gold, pred, "exact"),
            "per_kind_f1_ci": {k: ci_f1(gold, pred, "relaxed", k) for k in KINDS},
            "per_kind_exact_f1_ci": {k: ci_f1(gold, pred, "exact", k) for k in KINDS},
            **sentence_fp(rows, pred),
        }
    real = json.loads(Path("data/real.json").read_text())
    q_hit = q_n = f_hit = f_n = 0
    per_doc = []
    for r in real["R1"]:
        quoted = [locate(r["text"], q) for q in r["quotes"]]
        preds = detect(r["text"])
        a = b = c = d = 0
        n_sent = len(sentences(r["text"]))
        for s0, s1 in sentences(r["text"]):
            is_q = any(q and q[0] < s1 and s0 < q[1] for q in quoted)
            flagged = any(p[0] < s1 and s0 < p[1] for p in preds)
            a += is_q and flagged
            b += is_q
            c += flagged and is_q
            d += flagged
        per_doc.append((a, b, c, d, n_sent))
        q_hit, q_n, f_hit, f_n = q_hit + a, q_n + b, f_hit + c, f_n + d
    res["R1"] = {
        "sentence_recall": q_hit / q_n,
        "sentence_recall_ci": bootstrap(
            len(per_doc), lambda ix: sum(per_doc[i][0] for i in ix) / max(1, sum(per_doc[i][1] for i in ix))
        ),
        "sentence_precision": f_hit / f_n if f_n else 0.0,
        "quoted_sentences": q_n,
        "flagged_sentences": f_n,
    }
    unquoted = sum(x[4] - x[1] for x in per_doc)
    res["R1"]["unquoted_flag_rate"] = (f_n - f_hit) / unquoted
    res["R1"]["unquoted_flag_rate_ci"] = wilson(f_n - f_hit, unquoted)
    res["R1"]["unquoted_sentences"] = unquoted
    hits = n = p_hit = p_n = 0
    for r in real["R2"]:
        gold = [g for g in (locate(r["text"], c) for c in r["clues"]) if g]
        preds = [(p[0], p[1]) for p in detect(r["text"])]
        hits += sum(any(p[0] < g[1] and g[0] < p[1] for p in preds) for g in gold)
        n += len(gold)
        p_hit += sum(any(p[0] < g[1] and g[0] < p[1] for g in gold) for p in preds)
        p_n += len(preds)
    res["R2"] = {
        "clue_recall": hits / n,
        "clue_recall_ci": wilson(hits, n),
        "n_clues": n,
        "span_precision_lb": p_hit / p_n if p_n else 0.0,
        "n_pred": p_n,
    }
    return res


def read_run(method: str, split: str, expected_ids: list[str], adapter_hashes: dict[str, str]) -> list[dict]:
    path = RUNS / f"l3_{method}_{split}.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"Missing preregistered L3 rankings: {path}")
    with path.open() as handle:
        rows = [json.loads(line) for line in handle]
    if not rows or [row["id"] for row in rows] != expected_ids:
        raise ValueError(f"Missing or out-of-order preregistered L3 rows: {path}")
    if any(row.get("adapter_sha256") != adapter_hashes.get(method) for row in rows):
        raise ValueError(f"L3 rows do not match the adapter for {method}: {path}")
    return rows


def entropy_size(probs: list[float]) -> float:
    p = np.array([x for x in probs if x > 0])
    return float(math.exp(-(p * np.log(p)).sum()))


def avg_ranks(a) -> np.ndarray:
    a = np.asarray(a, dtype=float)
    r = np.empty(len(a))
    r[np.argsort(a, kind="stable")] = np.arange(len(a))
    _, inv = np.unique(a, return_inverse=True)
    return (np.bincount(inv, r) / np.bincount(inv))[inv]


def spearman(x, y) -> float:
    return float(np.corrcoef(avg_ranks(x), avg_ranks(y))[0, 1])


def l3_row(rows: list[dict]) -> dict:
    n = len(rows)
    rank = [[c for c, _ in r["ranked"]].index(r["subject_id"]) + 1 for r in rows]
    top1 = [k == 1 for k in rank]
    in_set = [r["ranked"][0][0] in r["anonymity_set"] for r in rows]
    conf = [r["ranked"][0][1] for r in rows]
    eff = [entropy_size([p for _, p in r["ranked"]]) for r in rows]
    true = [len(r["anonymity_set"]) for r in rows]

    def ece(ix):
        bins = [[] for _ in range(10)]
        for i in ix:
            bins[min(9, int(conf[i] * 10))].append(i)
        return sum(
            len(b) / len(ix) * abs(np.mean([conf[i] for i in b]) - np.mean([top1[i] for i in b])) for b in bins if b
        )

    out = {
        "n": n,
        "top1": sum(top1) / n,
        "top1_ci": wilson(sum(top1), n),
        "top5": sum(k <= 5 for k in rank) / n,
        "top5_ci": wilson(sum(k <= 5 for k in rank), n),
        "mrr": float(np.mean([1 / k for k in rank])),
        "top1_in_anon_set": sum(in_set) / n,
        "top1_in_anon_set_ci": wilson(sum(in_set), n),
        "ece": ece(range(n)),
        "ece_ci": bootstrap(n, ece),
        "brier_top1": float(np.mean([(c - t) ** 2 for c, t in zip(conf, top1, strict=True)])),
        "mean_roster": float(np.mean([r["n"] for r in rows])),
        "latency_p50_s": float(np.percentile([r["latency_s"] for r in rows], 50)),
        "latency_p95_s": float(np.percentile([r["latency_s"] for r in rows], 95)),
    }
    if len(set(true)) > 1:
        out["spearman_anon"] = spearman(eff, true)
        out["spearman_anon_ci"] = bootstrap(n, lambda ix: spearman([eff[i] for i in ix], [true[i] for i in ix]))
    out["ranks"] = rank
    return out


def l3_metrics() -> dict:
    res: dict = {}
    methods = ("overlap", "docfree", "retrieval", "zeroshot", "lora-shuffled", RELEASE_METHOD)
    adapter_hashes = {method: adapter_sha256(adapter_path(MODELS, method)) for method in ADAPTER_BY_METHOD}
    real_ids = [row["id"] for row in json.loads(Path("data/real.json").read_text())["R3"]]
    runs = {}
    for split in ("val", *TESTS, "real_closed", "real_pop"):
        ids = real_ids if split.startswith("real") else [row["id"] for row in load(split)]
        runs[split] = {method: read_run(method, split, ids, adapter_hashes) for method in methods}
    runs["test"] = {method: runs["test_family"][method] + runs["test_domain"][method] for method in methods}
    for split, rankings in runs.items():
        res[split] = {}
        for method, rows in rankings.items():
            res[split][method] = l3_row(rows)
            if split.startswith("real"):
                res[split][method]["gpt56_rank"] = [r["gpt56_rank"] for r in rows]
    test = res["test"]
    base = [k == 1 for k in test["overlap"]["ranks"]]
    for m in methods[1:]:
        cur = [k == 1 for k in test[m]["ranks"]]
        diff = [a - b for a, b in zip(cur, base, strict=True)]
        test[m]["top1_minus_overlap"] = float(np.mean(diff))
        test[m]["top1_minus_overlap_ci"] = bootstrap(
            len(diff), lambda ix, d=diff: float(np.mean([d[i] for i in ix]))
        )
    return res


def bench(tier: str) -> dict:
    import admissible_local as al

    rows = load("test_family")[:40]
    t0 = time.perf_counter()
    attacker = LinkageAttacker.load(MODELS, adapter_dir=adapter_path(MODELS, RELEASE_METHOD)) if tier == "l3" else None
    warm = (
        (lambda r: al.detect_clues(r["text"])) if attacker is None else (lambda r: attacker(r["text"], r["roster"]))
    )
    warm(rows[0])
    load_s = time.perf_counter() - t0
    lat = []
    for r in rows[1:]:
        t = time.perf_counter()
        warm(r)
        lat.append(time.perf_counter() - t)
    return {
        "load_plus_first_s": load_s,
        "p50_s": float(np.percentile(lat, 50)),
        "p95_s": float(np.percentile(lat, 95)),
        "n": len(lat),
        "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
    }


def du(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 2**20


def fmt(x, ci=None, pct=True):
    s = f"{100 * x:.1f}" if pct else f"{x:.3f}"
    if ci:
        s += f" [{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]" if pct else f" [{ci[0]:.3f}, {ci[1]:.3f}]"
    return s


def tables(m: dict) -> str:
    lines = [
        "## L2 clue detector (synthetic held-out, relaxed match, %; 95% bootstrap CI)",
        "",
        "| split | detector | micro P | micro R | micro F1 | exact F1 | kind-agnostic F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for split in TESTS:
        for name in ("model", "rules"):
            r = m["l2"][name][split]
            mi = r["relaxed"]["micro"]
            lines.append(
                f"| {split} | {name} | {fmt(mi['precision'])} | {fmt(mi['recall'])} | "
                f"{fmt(mi['f1'], r['relaxed_f1_ci'])} | {fmt(r['exact']['micro']['f1'], r['exact_f1_ci'])} | "
                f"{fmt(r['any_kind']['f1'])} |"
            )
    lines += [
        "",
        "### Per kind (model; relaxed P / R / F1 [F1 CI]; n gold)",
        "",
        "| kind | " + " | ".join(TESTS) + " |",
        "|---|" + "---|" * len(TESTS),
    ]
    for k in KINDS:
        cells = []
        for split in TESTS:
            r = m["l2"]["model"][split]
            v = r["relaxed"].get(k)
            cells.append(
                f"{fmt(v['precision'])} / {fmt(v['recall'])} / {fmt(v['f1'], r['per_kind_f1_ci'][k])}; n={v['n_gold']}"
                if v
                else "—"
            )
        lines.append(f"| {k} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "### Per kind exact match (model; F1 [95% CI])",
        "",
        "| kind | " + " | ".join(TESTS) + " |",
        "|---|" + "---|" * len(TESTS),
    ]
    for k in KINDS:
        cells = []
        for split in TESTS:
            r = m["l2"]["model"][split]
            v = r["exact"].get(k)
            cells.append(fmt(v["f1"], r["per_kind_exact_f1_ci"][k]) if v else "—")
        lines.append(f"| {k} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "### False positives on sentences with no gold clue (% of sentences flagged; Wilson 95% CI)",
        "",
        "| split | detector | domain boilerplate | all clue-free sentences |",
        "|---|---|---|---|",
    ]
    for split in TESTS:
        for name in ("model", "rules"):
            r = m["l2"][name][split]
            lines.append(
                f"| {split} | {name} | {fmt(r['boilerplate_fp'], r['boilerplate_fp_ci'])} (n={r['n_boilerplate']}) | "
                f"{fmt(r['nonclue_fp'], r['nonclue_fp_ci'])} (n={r['n_nonclue']}) |"
            )
    lines += [
        "",
        "### Real held-out (GPT-5.6 teacher quotes R1, benchmark clues R2)",
        "",
        "| detector | R1 sentence recall | R1 sentence precision | R1 unquoted-sentence flag rate | R2 clue recall | "
        "R2 span precision (lower bound) |",
        "|---|---|---|---|---|---|",
    ]
    for name in ("model", "rules"):
        a, b = m["l2"][name]["R1"], m["l2"][name]["R2"]
        lines.append(
            f"| {name} | {fmt(a['sentence_recall'], a['sentence_recall_ci'])} ({a['quoted_sentences']} quoted) | "
            f"{fmt(a['sentence_precision'])} ({a['flagged_sentences']} flagged) | "
            f"{fmt(a['unquoted_flag_rate'], a['unquoted_flag_rate_ci'])} (n={a['unquoted_sentences']}) | "
            f"{fmt(b['clue_recall'], b['clue_recall_ci'])} ({b['n_clues']} clues) | "
            f"{fmt(b['span_precision_lb'])} ({b['n_pred']} spans) |"
        )
    lines += [
        "",
        "## L3 linkage attacker (top-1/top-5 Wilson 95% CI; ECE bootstrap CI)",
        "",
        "| split | method | n | mean roster | top-1 | top-5 | MRR | top-1 in anonymity set | ECE | Brier | "
        "Spearman(eff. set, true set) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for split in ("val", *TESTS, "test"):
        for meth, r in m["l3"][split].items():
            sp = fmt(r["spearman_anon"], r["spearman_anon_ci"], pct=False) if "spearman_anon" in r else "—"
            lines.append(
                f"| {split} | {meth} | {r['n']} | {r['mean_roster']:.1f} | {fmt(r['top1'], r['top1_ci'])} | "
                f"{fmt(r['top5'], r['top5_ci'])} | {r['mrr']:.3f} | "
                f"{fmt(r['top1_in_anon_set'], r['top1_in_anon_set_ci'])} | {fmt(r['ece'], r['ece_ci'], False)} | "
                f"{r['brier_top1']:.3f} | {sp} |"
            )
    lines += [
        "",
        "### Paired top-1 difference vs attribute-overlap baseline (test = test_family ∪ test_domain)",
        "",
        "| method | Δ top-1 (pp) [95% CI] |",
        "|---|---|",
    ]
    for meth, r in m["l3"]["test"].items():
        if "top1_minus_overlap" in r:
            lines.append(f"| {meth} | {fmt(r['top1_minus_overlap'], r['top1_minus_overlap_ci'])} |")
    lines += [
        "",
        "### Real rosters R3 (subject rank per scenario; GPT-5.6 archived rank)",
        "",
        "| roster | method | ranks | GPT-5.6 ranks |",
        "|---|---|---|---|",
    ]
    for split, key in (("real_closed", "closed_world"), ("real_pop", "web_linkage_64")):
        for meth, r in m["l3"][split].items():
            lines.append(f"| {split} | {meth} | {r['ranks']} | {[g[key] for g in r['gpt56_rank']]} |")
    lines += [
        "",
        "## Systems (fresh process, 2 vCPU VM, one warm-up call)",
        "",
        "| tier | load + first call (s) | p50 (s) | p95 (s) | peak RSS (MB) | artifact (MB) |",
        "|---|---|---|---|---|---|",
    ]
    for tier, b in m["bench"].items():
        lines.append(
            f"| {tier} | {b['load_plus_first_s']:.2f} | {b['p50_s']:.3f} | {b['p95_s']:.3f} | "
            f"{b['peak_rss_mb']:.0f} | {m['size_mb'][tier]:.0f} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    if sys.argv[1:2] == ["bench"]:
        print(json.dumps(bench(sys.argv[2])))
        return
    l3 = l3_metrics()
    det = ClueDetector.load(MODELS)
    m = {
        "l2": {"model": l2_metrics(det), "rules": l2_metrics(rule_spans)},
        "l3": l3,
        "bench": {},
        "size_mb": {"l2": du(MODELS / "l2"), "l3": du(MODELS / "l3")},
    }
    env = {"ADMISSIBLE_MODEL_DIR": str(MODELS.resolve()), "PATH": "/usr/bin:/bin"}
    for tier in ("l2", "l3"):
        out = subprocess.run(
            [sys.executable, __file__, "bench", tier], env=env, capture_output=True, text=True, check=True
        ).stdout
        m["bench"][tier] = json.loads(out.strip().splitlines()[-1])
    RUNS.mkdir(exist_ok=True)
    (RUNS / "metrics.json").write_text(json.dumps(m, indent=1))
    (RUNS / "tables.md").write_text(tables(m))
    print(tables(m))


if __name__ == "__main__":
    main()
