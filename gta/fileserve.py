"""Serves given local files on 127.0.0.1 (random port + random path) while an upload runs.

Why: the Playwright Extension may not set <input type=file> directly (Chrome answers "Not allowed" to
DOM.setFileInputFiles unless the extension has file access). So the upload script fetches the file from here
inside the MCP server, passes it into the page in chunks, and the page builds a real File for YouTube/TikTok.
"""
import contextlib
import http.server
import secrets
import threading
from pathlib import Path


class _Handler(http.server.BaseHTTPRequestHandler):
    files = {}

    def do_GET(self):
        p = self.files.get(self.path)
        if not p:
            self.send_error(404)
            return
        data = Path(p).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def serve(paths):
    """with serve({"video": path, "cover": path}) as urls: urls["video"] -> http://127.0.0.1:port/<token>/video"""
    token = secrets.token_urlsafe(16)
    files = {f"/{token}/{k}": str(v) for k, v in paths.items() if v}
    handler = type("H", (_Handler,), {"files": files})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        yield {k: f"http://127.0.0.1:{port}/{token}/{k}" for k, v in paths.items() if v}
    finally:
        srv.shutdown()
        srv.server_close()
