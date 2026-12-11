"""Local web server for Preview / Debug, like Construct 2's built-in preview server."""
from __future__ import annotations

import functools
import shutil
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..model.aces import Catalog
from ..model.project import Project
from .html5 import Html5Build, build_preview


class _Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "application/javascript",
                      ".json": "application/json", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".webm": "video/webm",
                      ".mp4": "video/mp4", ".wasm": "application/wasm", ".svg": "image/svg+xml"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


class PreviewServer:
    """Serves each preview from its own fresh folder under one local port."""

    def __init__(self, port: int = 0):
        self.root = Path(tempfile.mkdtemp(prefix="linstruct-preview-"))
        handler = functools.partial(_Handler, directory=str(self.root))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.count = 0
        self.last: Html5Build | None = None

    def publish(self, proj: Project, install: str, layout_name: str | None = None, debug: bool = False,
                catalog: Catalog | None = None) -> str:
        cat = catalog or Catalog.load(install)
        self.count += 1
        for old in self.root.iterdir():          # keep only the latest few previews
            try:
                if int(old.name) < self.count - 3:
                    shutil.rmtree(old, ignore_errors=True)
            except ValueError:
                pass
        out = self.root / str(self.count)
        self.last = build_preview(proj, cat, install, out, first_layout=layout_name, debug=debug)
        page = "debug.html" if debug else "preview.html"
        return f"http://127.0.0.1:{self.port}/{self.count}/{page}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(self.root, ignore_errors=True)
