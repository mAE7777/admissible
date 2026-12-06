import shutil
import tarfile

from admissible_local import integrity
from admissible_local.fetch import ASSETS, sha256
from scripts import package_release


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
