from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_receipt_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ADMISSIBLE_SIGNING_KEY", str(tmp_path / "receipt.ed25519"))


@pytest.fixture(autouse=True)
def isolated_local_model_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADMISSIBLE_MODEL_DIR", raising=False)
