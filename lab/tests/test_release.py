import json
import shutil
import sys
import tarfile
from types import SimpleNamespace

import pytest

from admissible_local import integrity
from admissible_local.fetch import ASSETS, sha256
from scripts import package_release
from train import l3_run


def test_repackaged_model_files_match_gate_manifest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    package = tmp_path / "admissible_local"
    package.mkdir()
    monkeypatch.setattr(integrity, "__file__", str(package / "integrity.py"))
    monkeypatch.setattr(package_release, "merged_l3", lambda stage: shutil.copytree("models/l3", stage))
    installed = tmp_path / "installed"
    monkeypatch.setenv("ADMISSIBLE_MODEL_DIR", str(installed))

    try:
        for revision in (b"original", b"rebuilt"):
            for tier in ASSETS:
                model = tmp_path / "models" / tier / "weights"
                model.parent.mkdir(parents=True, exist_ok=True)
                model.write_bytes(revision)
            package_release.main()
            integrity._manifest.cache_clear()
            for tier, name in ASSETS.items():
                archive = tmp_path / "dist" / name
                with tarfile.open(archive) as tar:
                    tar.extractall(installed, filter="data")
                assert (installed / tier / "weights").read_bytes() == revision
                assert integrity.verified_model_version(tier) == f"models-v0.1/sha256:{sha256(archive)}"
    finally:
        integrity._manifest.cache_clear()


def test_package_merges_same_regular_adapter_as_rank_despite_disabled_legacy_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    l3 = tmp_path / "models/l3"
    for name in ("base", "adapter", "adapter-shuffled"):
        (l3 / name).mkdir(parents=True)
    (l3 / "base/LICENSE").write_text("license")
    (l3 / "config.json").write_text(json.dumps({"adapter": False, "top_k": 8, "epsilon": 0.01}))
    regular = l3 / "adapter/adapter_model.safetensors"
    regular.write_bytes(b"selected")
    (l3 / "adapter-shuffled/adapter_model.safetensors").write_bytes(b"ablation")

    def save(base):
        base.mkdir(parents=True, exist_ok=True)
        (base / "model.safetensors").write_bytes(b"merged")

    merged = SimpleNamespace(eval=lambda: None, save_pretrained=save)
    base = SimpleNamespace(to=lambda _device: base)
    loaded = []

    def load_adapter(model, path, *, local_files_only):
        assert model is base and local_files_only
        loaded.append(path.resolve())
        return SimpleNamespace(merge_and_unload=lambda: merged)

    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
        AutoModelForCausalLM=SimpleNamespace(from_pretrained=lambda *_args, **_kwargs: base),
        AutoTokenizer=SimpleNamespace(from_pretrained=lambda *_args, **_kwargs: SimpleNamespace(
            save_pretrained=lambda _path: None,
        )),
    ))
    monkeypatch.setitem(sys.modules, "peft", SimpleNamespace(
        PeftModel=SimpleNamespace(from_pretrained=load_adapter),
    ))
    monkeypatch.setattr(l3_run, "load", lambda _split: [
        {"id": "1", "text": "a", "subject_id": "a", "anonymity_set": ["a"], "roster": [{"id": "a"}]},
    ])
    monkeypatch.setattr(l3_run.LinkageAttacker, "__call__", lambda *_args: SimpleNamespace(ranked=[("a", 1.0)]))

    l3_run.rank(SimpleNamespace(method="lora", split="val", device="cpu", limit=None))
    (l3 / "embedder").mkdir()
    stage = tmp_path / "stage"
    package_release.merged_l3(stage)
    ranking = json.loads((tmp_path / "runs/l3_lora_val.jsonl").read_text())
    config = json.loads((stage / "config.json").read_text())
    assert loaded == [regular.parent, regular.parent]
    assert ranking["adapter_sha256"] == config["adapter_sha256"] == sha256(regular)
    assert config["lora_merged"] and not config["adapter"]
    assert (stage / "base/model.safetensors").read_bytes() == b"merged"

    shutil.copytree(stage / "base", l3 / "base", dirs_exist_ok=True)
    shutil.copy(stage / "config.json", l3 / "config.json")
    repackaged = tmp_path / "cannot-merge-twice"
    with pytest.raises(ValueError, match="already merged"):
        package_release.merged_l3(repackaged)
    assert loaded == [regular.parent, regular.parent]
    assert not repackaged.exists()

    (l3 / "config.json").write_text(json.dumps({"adapter": False, "top_k": 8, "epsilon": 0.01}))
    regular.unlink()
    with pytest.raises(FileNotFoundError, match="adapter/adapter_model"):
        package_release.merged_l3(tmp_path / "cannot-ship-base")
    assert not (tmp_path / "cannot-ship-base").exists()
