"""Live server metrics (Member D).

Counting happens in MetricsMiddleware, a plain ASGI wrapper around the whole app:
it sees every WebSocket frame and HTTP body on the way in and out, so A's and
B's code needs NO hooks. The protocol is decided by the URL path.

msgs/sec is measured from the store's seq counter (unique stored messages), so
retries and duplicates are not counted twice.
"""
import json
import threading
import time
from collections import Counter, deque

# path -> protocol label. Anything not listed (metrics page, client files) is ignored.
PROTOCOL_PATHS = {
    "/ws/json": "ws-json",                                      # A's JSON WebSocket
    "/ws": "ws-cmp",                                            # B's CMP WebSocket
    "/send": "http-sse", "/events": "http-sse", "/sync": "http-sse",   # B's Protocol 2
}
REST_PATHS = ("/register", "/login", "/logout", "/me", "/users", "/history", "/groups")


def protocol_for(path):
    if path in PROTOCOL_PATHS:
        return PROTOCOL_PATHS[path]
    if path.startswith(REST_PATHS):
        return "rest"
    return None


def _empty():
    return {"frames_in": 0, "frames_out": 0, "bytes_in": 0, "bytes_out": 0}


class Metrics:
    def __init__(self):
        self.started = time.time()
        self.lock = threading.Lock()
        self.per_protocol = {}
        self.errors = Counter()               # error code -> count
        self.http_requests = 0
        self.samples = deque(maxlen=120)      # (time, last_seq) for msgs/sec

    def _p(self, proto):
        return self.per_protocol.setdefault(proto, _empty())

    def frame_in(self, proto, nbytes):
        with self.lock:
            p = self._p(proto)
            p["frames_in"] += 1
            p["bytes_in"] += nbytes

    def frame_out(self, proto, nbytes):
        with self.lock:
            p = self._p(proto)
            p["frames_out"] += 1
            p["bytes_out"] += nbytes

    def error(self, code):
        with self.lock:
            self.errors[code] += 1

    def request(self):
        with self.lock:
            self.http_requests += 1

    def msgs_per_sec(self, last_seq, window=5.0):
        """Unique messages stored per second over the last `window` seconds."""
        now = time.time()
        with self.lock:
            self.samples.append((now, last_seq))
            old = next(((t, s) for t, s in self.samples if now - t <= window), None)
        if old is None or now - old[0] < 0.5:
            return 0.0
        return round((last_seq - old[1]) / (now - old[0]), 1)

    def snapshot(self, connections, last_seq, store_stats=None):
        rate = self.msgs_per_sec(last_seq)
        with self.lock:
            per = {k: dict(v) for k, v in self.per_protocol.items()}
            totals = _empty()
            for v in per.values():
                for k in totals:
                    totals[k] += v[k]
            return {
                "uptime_s": round(time.time() - self.started, 1),
                "connections": connections,
                "msgs_per_sec": rate,
                "messages_total": last_seq,
                "per_protocol": per,
                "totals": totals,
                "errors": dict(self.errors),
                "errors_total": sum(self.errors.values()),
                "http_requests": self.http_requests,
                "store": store_stats or {},
            }


metrics = Metrics()


def _error_code(text):
    """Cheap check for an outgoing error frame (JSON or B's CMP 'ERR|CODE|...')."""
    if text.startswith("ERR|"):
        return text.split("|")[1] if text.count("|") else "ERR"
    if '"error"' in text:
        try:
            env = json.loads(text)
            if isinstance(env, dict) and env.get("type") == "error":
                return env.get("code", "ERROR")
        except ValueError:
            pass
    return None


class MetricsMiddleware:
    """ASGI middleware: app.add_middleware(MetricsMiddleware)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        proto = protocol_for(scope.get("path", "")) if scope["type"] in ("http", "websocket") else None
        if proto is None:
            return await self.app(scope, receive, send)

        async def counted_receive():
            msg = await receive()
            t = msg["type"]
            if t == "websocket.receive":
                data = msg.get("text")
                n = len(data.encode()) if data is not None else len(msg.get("bytes") or b"")
                metrics.frame_in(proto, n)
            elif t == "http.request" and msg.get("body"):
                metrics.frame_in(proto, len(msg["body"]))
            return msg

        async def counted_send(msg):
            t = msg["type"]
            if t == "websocket.send":
                text = msg.get("text")
                n = len(text.encode()) if text is not None else len(msg.get("bytes") or b"")
                metrics.frame_out(proto, n)
                if text:
                    code = _error_code(text)
                    if code:
                        metrics.error(code)
            elif t == "http.response.start":
                metrics.request()
                if msg["status"] >= 400:
                    metrics.error(f"HTTP_{msg['status']}")
            elif t == "http.response.body" and msg.get("body"):
                metrics.frame_out(proto, len(msg["body"]))
            await send(msg)

        await self.app(scope, counted_receive, counted_send)
