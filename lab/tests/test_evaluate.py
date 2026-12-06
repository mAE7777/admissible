import json
from types import SimpleNamespace

import pytest

from train import evaluate, l3_run


@pytest.mark.parametrize("ids", [None, [], ["case-1"], ["case-2", "case-1"]])
def test_evaluation_rejects_missing_or_misaligned_shuffled_rankings(tmp_path, monkeypatch, ids):
    monkeypatch.setattr(evaluate, "RUNS", tmp_path)
    rows = [{"id": case} for case in ("case-1", "case-2")]
    for method in ("overlap", "docfree", "retrieval", "zeroshot", "lora"):
        (tmp_path / f"l3_{method}_val.jsonl").write_text("\n".join(map(json.dumps, rows)))
    shuffled = tmp_path / "l3_lora-shuffled_val.jsonl"
    if ids is not None:
        shuffled.write_text("\n".join(json.dumps({"id": case}) for case in ids))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "real.json").write_text('{"R3":[]}')
    monkeypatch.setattr(evaluate, "load", lambda _split: rows)

    with pytest.raises(FileNotFoundError if ids is None else ValueError, match=shuffled.name):
        evaluate.l3_metrics()


def test_shuffled_rank_command_loads_adapter_and_writes_distinct_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    row = {"id": "case-1", "subject_id": "a", "anonymity_set": ["a"], "text": "a", "roster": [{"id": "a"}]}
    monkeypatch.setattr(l3_run, "load", lambda _split: [row])

    def load_adapter(_path, *, use_adapter, device):
        assert use_adapter and device == "cpu"
        return lambda _text, _roster: SimpleNamespace(ranked=[("a", 1.0)])

    monkeypatch.setattr(l3_run.LinkageAttacker, "load", load_adapter)
    l3_run.rank(SimpleNamespace(method="lora-shuffled", split="val", limit=None, device="cpu"))
    output = tmp_path / "runs" / "l3_lora-shuffled_val.jsonl"
    assert json.loads(output.read_text())["ranked"] == [["a", 1.0]]
