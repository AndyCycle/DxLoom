from harness import Harness, DEFAULT_RULES
from common import P
import json, hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, BoundedSemaphore
from workflow import Flow, BLOCKS
from ark import Ark
import argparse, webbrowser

models = [
    "doubao-seed-" + n
    for n in ("2-0-mini-260428", "2-0-lite-260428", "2-1-pro-260628", "2-1-pro-260915")
]
slots = BoundedSemaphore(3)


class Registry:
    def __init__(self, path):
        self.path = path
        self.lock = Lock()
        self.error = None
        self.last = path.read_bytes()
        self.current = Harness(path)
        self.free = Harness(None, self.current.catalog)

    def get(self):
        with self.lock:
            try:
                data = self.path.read_bytes()
                if data != self.last:
                    new = Harness(self.path, self.current.catalog)
                    if not new.version.endswith(hashlib.sha256(data).hexdigest()[:12]):
                        raise ValueError()
                    if self.current.rules.keys() - new.rules.keys():
                        raise ValueError()
                    self.current = new
                    self.last = data
                self.error = None
            except (ValueError, TypeError, KeyError, AttributeError, OSError):
                self.error = "新版字典校验失败，继续使用上次通过的版本"
            return self.current


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, obj, status=200):
        html = isinstance(obj, bytes)
        data = obj if html else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header(
            "Content-Type",
            ("text/html" if html else "application/json") + "; charset=utf-8",
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            return self.send((P / "studio.html").read_bytes())
        if self.path == "/search":
            return self.send((P / "index.html").read_bytes())
        if self.path == "/modules":
            h = reg.get()
            return self.send(
                dict(
                    blocks=BLOCKS,
                    models=models if model else [],
                    version=h.version,
                    counts=[
                        len(h.rules),
                        len(h.catalog.data["cn"]),
                        len(h.catalog.data["mms"]),
                    ],
                    snapshot=h.catalog.snapshot,
                    update_error=reg.error,
                )
            )
        if self.path == "/health":
            return self.send(dict(version=reg.get().version, error=reg.error))
        self.send({}, 404)

    def do_POST(self):
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin") not in (None, url)
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send({}, 403)
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n <= 2000000:
                raise ValueError()
            x = json.loads(self.rfile.read(n))
            h = reg.get()
            if self.path == "/workflow":
                selected = x.get("model")
                if selected and selected not in models:
                    raise ValueError("模型不在服务配置中")
                chosen = Ark(selected) if selected and model else model
                flow = Flow(x["workflow"], h, reg.free, chosen)
                events = flow.events(x["records"], x.get("allow_remote", False))
                first = next(events)
                if not slots.acquire(blocking=False):
                    return self.send({"error": "工作流繁忙，请稍后再试"}, 429)
                try:
                    self.send_response(200)
                    self.send_header(
                        "Content-Type", "application/x-ndjson; charset=utf-8"
                    )
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()

                    def emit(v):
                        self.wfile.write(
                            (json.dumps(v, ensure_ascii=False) + "\n").encode()
                        )
                        self.wfile.flush()

                    try:
                        emit(dict(first, update_error=reg.error))
                        for event in events:
                            emit(event)
                    except (ValueError, TypeError, KeyError, AttributeError):
                        emit({"error": "请检查字段和场景约束"})
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                finally:
                    slots.release()
                return
            if x.get("catalog_only"):
                h = reg.free
            if self.path == "/search":
                result = h.search(x["text"], 300)
            elif self.path == "/code":
                result = h.run(x, model)
            else:
                return self.send({}, 404)
            self.send(dict(result, update_error=reg.error))
        except ValueError as e:
            self.send({"error": str(e)[:160]}, 400)
        except (TypeError, AttributeError, KeyError):
            self.send({"error": "请检查输入字段"}, 400)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8778)
    p.add_argument("--model")
    p.add_argument("--open", action="store_true")
    a = p.parse_args()
    model = None
    if a.model:
        from ark import Ark

        model = Ark(a.model)
    reg = Registry(DEFAULT_RULES)
    host = "127.0.0.1:" + str(a.port)
    url = "http://" + host
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(url, flush=True)
    if a.open:
        webbrowser.open(url)
    server.serve_forever()
