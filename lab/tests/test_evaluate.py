import json
import sys
from types import SimpleNamespace

import pytest

from train import evaluate, l3_run
from train.l3_artifacts import adapter_path, adapter_sha256


def write_adapter(models, method):
    path = adapter_path(models, method)
    path.mkdir(parents=True)
    (path / "adapter_model.safetensors").write_bytes(method.encode())
    return path


@pytest.mark.parametrize("ids", [None, [], ["case-1"], ["case-2", "case-1"]])
def test_evaluation_rejects_missing_or_misaligned_shuffled_rankings(tmp_path, monkeypatch, ids):
    monkeypatch.setattr(evaluate, "RUNS", tmp_path)
    monkeypatch.setattr(evaluate, "MODELS", tmp_path / "models")
    shuffled_adapter = write_adapter(evaluate.MODELS, "lora-shuffled")
    regular_adapter = write_adapter(evaluate.MODELS, "lora")
    rows = [{"id": case} for case in ("case-1", "case-2")]
    for method in ("overlap", "docfree", "retrieval", "zeroshot", "lora"):
        extra = {"adapter_sha256": adapter_sha256(regular_adapter)} if method == "lora" else {}
        (tmp_path / f"l3_{method}_val.jsonl").write_text("\n".join(json.dumps(row | extra) for row in rows))
    shuffled = tmp_path / "l3_lora-shuffled_val.jsonl"
    if ids is not None:
        shuffled.write_text("\n".join(
            json.dumps({"id": case, "adapter_sha256": adapter_sha256(shuffled_adapter)}) for case in ids
        ))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "real.json").write_text('{"R3":[]}')
    monkeypatch.setattr(evaluate, "load", lambda _split: rows)

    with pytest.raises(FileNotFoundError if ids is None else ValueError, match=shuffled.name):
        evaluate.l3_metrics()


@pytest.mark.parametrize("adapter_method", [None, "lora", "lora-shuffled"])
def test_evaluation_checks_shuffled_adapter_identity(tmp_path, monkeypatch, adapter_method):
    monkeypatch.setattr(evaluate, "RUNS", tmp_path)
    hashes = {method: adapter_sha256(write_adapter(tmp_path, method)) for method in ("lora", "lora-shuffled")}
    row = {"id": "case-1"}
    if adapter_method is not None:
        row["adapter_sha256"] = hashes[adapter_method]
    (tmp_path / "l3_lora-shuffled_val.jsonl").write_text(json.dumps(row))
    if adapter_method == "lora-shuffled":
        assert evaluate.read_run("lora-shuffled", "val", ["case-1"], hashes) == [row]
    else:
        with pytest.raises(ValueError, match="do not match the adapter for lora-shuffled"):
            evaluate.read_run("lora-shuffled", "val", ["case-1"], hashes)


def test_shuffled_rank_command_loads_adapter_and_writes_distinct_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    row = {"id": "case-1", "subject_id": "a", "anonymity_set": ["a"], "text": "a", "roster": [{"id": "a"}]}
    monkeypatch.setattr(l3_run, "load", lambda _split: [row])
    adapter = write_adapter(l3_run.MODELS, "lora-shuffled")
    write_adapter(l3_run.MODELS, "lora")
    l3_run.write_config(False, 0.05)

    base = SimpleNamespace(to=lambda _device: base)
    merged = SimpleNamespace(eval=lambda: None)

    def merge_adapter(model, path, *, local_files_only):
        assert model is base and path == adapter and local_files_only
        return SimpleNamespace(merge_and_unload=lambda: merged)

    def rank(attacker, _text, _roster):
        assert attacker.model is merged
        return SimpleNamespace(ranked=[("a", 1.0)])

    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
        AutoModelForCausalLM=SimpleNamespace(from_pretrained=lambda *_args, **_kwargs: base),
        AutoTokenizer=SimpleNamespace(from_pretrained=lambda *_args, **_kwargs: None),
    ))
    monkeypatch.setitem(sys.modules, "peft", SimpleNamespace(
        PeftModel=SimpleNamespace(from_pretrained=merge_adapter),
    ))
    monkeypatch.setattr(l3_run.LinkageAttacker, "__call__", rank)
    l3_run.rank(SimpleNamespace(method="lora-shuffled", split="val", limit=None, device="cpu"))
    output = tmp_path / "runs" / "l3_lora-shuffled_val.jsonl"
    result = json.loads(output.read_text())
    assert result["ranked"] == [["a", 1.0]]
    assert result["adapter_sha256"] == adapter_sha256(adapter)

    (adapter / "adapter_model.safetensors").unlink()
    with pytest.raises(FileNotFoundError, match="adapter-shuffled"):
        l3_run.rank(SimpleNamespace(method="lora-shuffled", split="val", limit=None, device="cpu"))
