"""Loopback-only HTTP entry point. Never serve the database or arbitrary paths."""

import argparse
import json
import os
import shutil
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .language import AppleRanker
from .store import Conflict, Invalid, Store, encode
from .subscription import Subscription

STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/chat.js": ("chat.js", "text/javascript"),
    "/chat.css": ("chat.css", "text/css"),
    "/": ("index.html", "text/html"),
    "/memory.js": ("memory.js", "text/javascript"),
    "/memory.css": ("memory.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/app.css": ("app.css", "text/css"),
    "/hills.svg": ("hills.svg", "image/svg+xml"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Paths and payloads stay out of logs.

    def reply(self, status, data, mime="application/json"):
        content = data if isinstance(data, bytes) else encode(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'; object-src 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def handle_api(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin", "http://" + host) != "http://" + host
            or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")
        ):
            return self.reply(403, {"error": "仅允许本机同源访问"})
        path = urlsplit(self.path).path
        store = self.server.store
        if self.command == "GET":
            if path in ASSETS:
                name, mime = ASSETS[path]
                return self.reply(200, (STATIC / name).read_bytes(), mime)
            if path == "/api/connection":
                return self.reply(200, store.connection())
            if path.startswith("/api/item/"):
                return self.reply(200, store.read(path.removeprefix("/api/item/")))
        elif path == "/api/command":
            if (
                self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
            ):
                return self.reply(403, {"error": "需要同源 JSON 请求"})
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 40000:
                return self.reply(413, {"error": "输入过长"})
            data = json.loads(self.rfile.read(size).decode())
            encode(data).encode("utf-8")  # reject unpaired surrogates before storage
            return self.reply(200, {"value": store.command(data)})
        self.reply(404, {"error": "未找到"})

    def do_GET(self):
        try:
            self.handle_api()
        except Invalid as exc:
            self.reply(409 if isinstance(exc, Conflict) else 400, {"error": str(exc)})
        except (ValueError, UnicodeError, RecursionError):
            self.reply(400, {"error": "输入格式无效"})
        except sqlite3.Error:
            self.reply(503, {"error": "本地数据库暂不可用，请重试"})

    do_POST = do_GET


def server(db, port, client=None):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.store = Store(db, client, AppleRanker())
    return http


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="知行 · Zhixing")
    parser.add_argument("--port", type=int, default=18108)
    parser.add_argument(
        "--data", type=Path, default=Path.home() / ".local/share/zhixing"
    )
    parser.add_argument(
        "--codex", action="store_true", help="允许本机通过官方 ChatGPT 订阅使用文字对话"
    )
    args = parser.parse_args()
    os.umask(0o077)
    args.data.mkdir(parents=True, exist_ok=True)
    cli = shutil.which("codex") if args.codex else None
    client = Subscription(args.data, cli) if args.codex else None
    with server(args.data / "items.sqlite3", args.port, client) as http:
        print(f"知行 · http://127.0.0.1:{http.server_port}/", flush=True)
        http.serve_forever()
