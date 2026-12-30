"""Small local servers that stand in for Telegram and the source website.

Author: Faisal Ahmed
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs


class LocalServer:
    def __init__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.handle(self, b"")

            def do_POST(self):
                size = int(self.headers.get("Content-Length", 0))
                outer.handle(self, self.rfile.read(size))

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        # The bot drops its open connection when it stops, which is expected here.
        self.server.handle_error = lambda *args: None
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, handler, status, body, content_type):
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class FakeTelegram(LocalServer):
    """Answers Bot API calls and records everything the bot sends."""

    def __init__(self):
        super().__init__()
        self.calls = []  # (method, parameters or raw upload, time)
        self.updates = []
        self.failures = {}  # method -> how many times it should fail
        self.next_id = 100

    def add_update(self, content):
        self.next_id += 1
        self.updates.append({"update_id": self.next_id, **content})

    def send_text(self, user_id, text, username="someone"):
        user = {"id": user_id, "is_bot": False, "first_name": "Test", "username": username}
        message = {
            "message_id": self.next_id,
            "date": int(time.time()),
            "chat": {"id": user_id, "type": "private"},
            "from": user,
            "text": text,
        }
        if text.startswith("/"):
            length = len(text.split()[0])
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": length}]
        self.add_update({"message": message})

    def press_button(self, user_id, data):
        user = {"id": user_id, "is_bot": False, "first_name": "Test"}
        message = {
            "message_id": 1,
            "date": int(time.time()),
            "chat": {"id": user_id, "type": "private"},
            "text": "menu",
        }
        self.add_update(
            {
                "callback_query": {
                    "id": "1",
                    "from": user,
                    "chat_instance": "1",
                    "data": data,
                    "message": message,
                }
            }
        )

    def handle(self, handler, body):
        method = handler.path.rsplit("/", 1)[-1]
        if method == "getUpdates":
            offset = int(parse_qs(body.decode()).get("offset", ["0"])[0])
            result = [u for u in list(self.updates) if u["update_id"] >= offset]
            if not result:
                time.sleep(0.02)
        else:
            if self.failures.get(method, 0) > 0:
                self.failures[method] -= 1
                error = b'{"ok": false, "error_code": 502, "description": "Bad Gateway"}'
                return self.reply(handler, 502, error, "application/json")
            if handler.headers.get("Content-Type", "").startswith("multipart/"):
                self.calls.append((method, body, time.monotonic()))
            else:
                fields = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                self.calls.append((method, fields, time.monotonic()))
            result = self.result_for(method)
        payload = json.dumps({"ok": True, "result": result}).encode()
        self.reply(handler, 200, payload, "application/json")

    def result_for(self, method):
        if method == "getMe":
            return {"id": 1, "is_bot": True, "first_name": "Ops", "username": "ops_bot"}
        if method in ("sendMessage", "editMessageText", "sendDocument"):
            self.next_id += 1
            return {"message_id": self.next_id, "date": 0, "chat": {"id": 1, "type": "private"}}
        return True

    def sent(self, method, text=""):
        return [
            c for c in self.calls if c[0] == method and (not text or text in c[1].get("text", ""))
        ]


class FakeBookSite(LocalServer):
    """Two books per page, using the same HTML structure as the real site."""

    def __init__(self):
        super().__init__()
        self.status = 200

    def handle(self, handler, body):
        cards = "".join(
            f"""<article class="product_pod"><p class="star-rating Three"></p>
            <h3><a href="book_{n}/index.html" title="Café book {handler.path} {n}">Book</a></h3>
            <p class="price_color">£51.77</p>
            <p class="instock availability"> In stock </p></article>"""
            for n in (1, 2)
        )
        html = f'<html><head><meta charset="utf-8"></head><body>{cards}</body></html>'
        self.reply(handler, self.status, html.encode(), "text/html")
