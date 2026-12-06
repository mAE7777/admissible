from pathlib import Path

import uvicorn
from starlette.staticfiles import StaticFiles

from admissible.main import app


def serve(port: int) -> None:
    packaged_ui = Path(__file__).with_name("ui")
    ui = packaged_ui if packaged_ui.is_dir() else Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if not (ui / "index.html").is_file():
        raise FileNotFoundError("Built UI not found.")
    app.mount("/", StaticFiles(directory=ui, html=True), name="ui")
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False)
