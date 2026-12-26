"""Preview the generated API with conditional GETs and public read-only CORS."""
from argparse import ArgumentParser
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .common import digest


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Expose-Headers", "ETag")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "If-None-Match")
        self.end_headers()

    def send_head(self):
        path = Path(self.translate_path(self.path))
        root = Path(self.directory) / "v1"
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            self.send_error(HTTPStatus.NOT_FOUND)
            return None
        handle = path.open("rb")
        tag = '"' + digest(handle.read()) + '"'
        size = handle.tell()
        handle.seek(0)
        matches = self.headers.get("If-None-Match", "").split(",")
        if any(value.strip().removeprefix("W/") in ("*", tag) for value in matches):
            handle.close()
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", tag)
            self.end_headers()
            return None
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Length", str(size))
        self.send_header("ETag", tag)
        self.end_headers()
        return handle


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="public")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=args.root)).serve_forever()
