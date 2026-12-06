from pathlib import Path

from admissible_local.fetch import sha256


RELEASE_METHOD = "lora"
ADAPTER_BY_METHOD = {RELEASE_METHOD: "adapter", "lora-shuffled": "adapter-shuffled"}


def adapter_path(models: Path, method: str) -> Path:
    return models / "l3" / ADAPTER_BY_METHOD[method]


def adapter_sha256(adapter: Path) -> str:
    return sha256(adapter / "adapter_model.safetensors")
