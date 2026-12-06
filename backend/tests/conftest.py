from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_receipt_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ADMISSIBLE_SIGNING_KEY", str(tmp_path / "receipt.ed25519"))
