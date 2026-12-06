"""Pack models/ into release tarballs under dist/ and record their checksums for the fetch script.

The selected L3 LoRA adapter is merged into the base weights so inference needs no peft.
    uv run python scripts/package_release.py && gh release create models-v0.1 --prerelease dist/*.tar.gz
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
from pathlib import Path

from admissible_local.fetch import ASSETS, sha256
from admissible_local.integrity import FILE_MANIFEST

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from train.l3_artifacts import RELEASE_METHOD, adapter_path, adapter_sha256  # noqa: E402

MODELS, DIST = Path("models"), Path("dist")


def merged_l3(stage: Path) -> None:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    cfg = json.loads((MODELS / "l3/config.json").read_text())
    if cfg.get("lora_merged"):
        raise ValueError("L3 source weights are already merged; restore the unmerged Qwen base before packaging")
    adapter = adapter_path(MODELS, RELEASE_METHOD)
    digest = adapter_sha256(adapter)
    base = MODELS / "l3/base"
    shutil.copytree(MODELS / "l3/embedder", stage / "embedder")
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.bfloat16, local_files_only=True)
    model = PeftModel.from_pretrained(model, adapter, local_files_only=True).merge_and_unload()
    model.save_pretrained(stage / "base")
    AutoTokenizer.from_pretrained(base, local_files_only=True).save_pretrained(stage / "base")
    shutil.copy(base / "LICENSE", stage / "base/LICENSE")
    (stage / "config.json").write_text(
        json.dumps({**cfg, "adapter": False, "lora_merged": True, "adapter_sha256": digest}, indent=2)
    )


def main() -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    for tier in ASSETS:
        stage = DIST / "stage" / tier
        if tier == "l2":
            shutil.copytree(MODELS / "l2", stage)
        else:
            merged_l3(stage)
    sums = {}
    files = {}
    for tier, name in ASSETS.items():
        archive = DIST / name
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(DIST / "stage" / tier, arcname=tier)
        files[tier] = {}
        with tarfile.open(archive, "r|gz") as tar:
            for member in tar:
                if member.isdir():
                    continue
                if not member.isfile() or (handle := tar.extractfile(member)) is None:
                    raise ValueError(f"Expected a regular model file: {member.name}")
                with handle:
                    files[tier][member.name] = hashlib.file_digest(handle, "sha256").hexdigest()
        sums[name] = sha256(archive)
    shutil.rmtree(DIST / "stage")
    package = Path("admissible_local")
    (package / FILE_MANIFEST).write_text(json.dumps(files, indent=2, sort_keys=True) + "\n")
    (package / "SHA256SUMS.json").write_text(json.dumps(sums, indent=2) + "\n")
    print(sums)


if __name__ == "__main__":
    main()
