import subprocess  # noqa: S404
from pathlib import Path
from shutil import which

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        if version == "editable":
            return
        pnpm = which("pnpm")
        if not pnpm:
            raise RuntimeError("Building Admissible from source requires Node.js and pnpm on PATH.")
        subprocess.run([pnpm, "install", "--frozen-lockfile"], cwd=self.root, check=True)  # noqa: S603
        subprocess.run([pnpm, "build"], cwd=self.root, check=True)  # noqa: S603
        ui = Path(self.root) / "frontend" / "dist"
        if not (ui / "index.html").is_file():
            raise RuntimeError("Frontend build did not produce index.html.")
        build_data["force_include"][str(ui)] = "admissible/ui"
