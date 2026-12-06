"""Pack models/ into release tarballs under dist/ and record their checksums for the fetch script.

If the L3 config keeps the LoRA adapter, it is merged into the base weights so inference needs no peft.
    uv run python scripts/package_release.py && gh release create models-v0.1 --prerelease dist/*.tar.gz
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
from pathlib import Path

from admissible_local.fetch import ASSETS, sha256
from admissible_local.integrity import FILE_MANIFEST

MODELS, DIST = Path("models"), Path("dist")


def merged_l3(stage: Path) -> None:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    cfg = json.loads((MODELS / "l3/config.json").read_text())
    shutil.copytree(MODELS / "l3/embedder", stage / "embedder")
    if cfg["adapter"]:
        model = AutoModelForCausalLM.from_pretrained(MODELS / "l3/base", torch_dtype=torch.bfloat16)
        model = PeftModel.from_pretrained(model, MODELS / "l3/adapter").merge_and_unload()
        model.save_pretrained(stage / "base")
        AutoTokenizer.from_pretrained(MODELS / "l3/base").save_pretrained(stage / "base")
        shutil.copy(MODELS / "l3/base/LICENSE", stage / "base/LICENSE")
    else:
        shutil.copytree(MODELS / "l3/base", stage / "base", ignore=shutil.ignore_patterns(".cache"))
    (stage / "config.json").write_text(json.dumps({**cfg, "adapter": False, "lora_merged": cfg["adapter"]}, indent=2))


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
