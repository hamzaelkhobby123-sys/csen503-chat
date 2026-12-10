"""End-to-end test of Protocol 2 (JSON over HTTP + SSE) against a RUNNING server,
plus cross-protocol checks (HTTP <-> CMP/WebSocket through the same core).

1. Start the server:  python -m uvicorn server.main:app --host 0.0.0.0 --port 8000
2. In another terminal:  python bench/test_http_live.py
Run with REQUIRE_AUTH unset (default). Uses only the standard library plus `websockets`.
"""
import asyncio
import json
import queue
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

import websockets

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
WS = BASE.replace("http", "ws", 1) + "/ws"


def post(path, payload, raw=None):
    data = raw if raw is not None else json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get_json(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as r:
        return json.loads(r.read())


def msg(frm, to, body="hello"):
    return {"v": 1, "type": "msg", "id": str(uuid.uuid4()), "from": frm, "to": to,
            "body": body, "ts": int(time.time())}


class Sse:
    """Tiny SSE client: a thread parses the stream into events."""

    def __init__(self, path, headers=None):
        req = urllib.request.Request(BASE + path, headers=headers or {})
        self.resp = urllib.request.urlopen(req, timeout=30)
        self.q = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        ev = {}
        try:
            for raw in self.resp:
                line = raw.decode().rstrip("\r\n")
                if line == "":
                    if ev:
                        self.q.put(ev)
                        ev = {}
                elif not line.startswith(":"):
                    key, _, value = line.partition(":")
                    ev[key] = value.lstrip(" ")
        except Exception:
            pass

    def next(self, name, timeout=3, match=None):
        end = time.time() + timeout
        while True:
            left = end - time.time()
            if left <= 0:
                raise AssertionError(f"timeout waiting for SSE event {name!r}")
            try:
                ev = self.q.get(timeout=left)
            except queue.Empty:
                continue
            if ev.get("event") == name and (match is None or match(ev)):
                return ev

    def quiet(self, secs=0.6):
        """Assert that no chat message arrives for a short while."""
        end = time.time() + secs
        while time.time() < end:
            try:
                ev = self.q.get(timeout=max(0.05, end - time.time()))
            except queue.Empty:
                return
            assert ev.get("event") != "msg", f"unexpected message {ev}"

    def close(self):
        try:
            self.resp.close()
        except Exception:
            pass


async def ws_expect(ws, prefix, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        frame = await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.time()))
        if frame == "PING":
            await ws.send("PONG")
        elif frame.startswith(prefix):
            return frame
    raise AssertionError(f"timeout waiting for {prefix!r}")


async def cross_protocol(run):
    d, e = f"dave{run}", f"erin{run}"
    async with websockets.connect(WS) as ws:
        await ws.send(f"HELLO|1|{d}|0")
        await ws_expect(ws, "SYNC|")

        m1 = msg(e, d, "from http")                              # HTTP -> CMP
        status, _ = await asyncio.to_thread(post, "/send", m1)
        assert status == 200
        frame = await ws_expect(ws, f"MSG|{m1['id']}|{e}|{d}|")
        assert frame.endswith("|from http")
        print("PASS HTTP send -> CMP client receives it")

        sse = await asyncio.to_thread(Sse, f"/events?user={e}")  # CMP -> HTTP SSE
        sse.next("sync")
        m2 = str(uuid.uuid4())
        await ws.send(f"MSG|{m2}|{d}|{e}|0|{int(time.time())}|from cmp")
        await ws_expect(ws, f"ACK|{m2}|")
        data = json.loads(sse.next("msg", match=lambda ev: json.loads(ev["data"])["id"] == m2)["data"])
        assert data["body"] == "from cmp"
        sse.close()
        print("PASS CMP send -> SSE client receives it")


def main():
    run = uuid.uuid4().hex[:6]
    a, b, c = f"alice{run}", f"bob.{run}", f"carol-{run}"

    sse_b = Sse(f"/events?user={b}")
    sse_b.next("sync")
    print("PASS SSE connect + sync")

    m = msg(a, b, "hi | there")
    status, ack = post("/send", m)
    assert status == 200 and ack["type"] == "ack" and ack["id"] == m["id"], (status, ack)
    ev = sse_b.next("msg")
    data = json.loads(ev["data"])
    assert data["id"] == m["id"] and data["body"] == "hi | there"
    assert ev["id"] == str(ack["seq"]), "SSE id must equal seq"
    print("PASS POST /send -> ack, pushed over SSE (id = seq)")

    status, ack2 = post("/send", m)
    assert status == 200 and ack2 == ack
    sse_b.quiet()
    print("PASS duplicate id: same ack, not delivered again")

    status, err = post("/send", None, raw=b"{not json")
    assert status == 400 and err["code"] == "BAD_FORMAT", (status, err)
    status, err = post("/send", {**msg(a, b), "from": "bad name"})
    assert status == 400 and err["code"] == "BAD_FORMAT", (status, err)
    status, err = post("/send", msg(a, b, "x" * 4001))
    assert status == 413 and err["code"] == "TOO_LARGE", (status, err)
    status, err = post("/send", {**msg(a, b), "body": ""})
    assert status == 400, (status, err)
    status, _ = post("/send", msg(a, b, "still alive"))
    assert status == 200
    print("PASS malformed input -> error envelope + HTTP status, server stays up")
    sse_b.close()

    m2 = msg(a, c, "while you were away")                        # carol is offline
    status, ack = post("/send", m2)
    assert status == 200
    sse_c = Sse(f"/events?user={c}")
    ev = sse_c.next("msg")
    assert json.loads(ev["data"])["id"] == m2["id"]
    sse_c.next("sync")
    last = ev["id"]
    sse_c.close()
    print("PASS offline replay when the SSE stream connects")

    sse_c2 = Sse(f"/events?user={c}", headers={"Last-Event-ID": last})
    sse_c2.next("sync")
    sse_c2.quiet()
    sse_c2.close()
    print("PASS reconnect with Last-Event-ID: nothing replayed twice")

    history = get_json(f"/sync?user={c}&since=0")
    assert any(x["id"] == m2["id"] for x in history)
    assert get_json(f"/sync?user={c}&since={last}") == []
    print("PASS GET /sync")

    asyncio.run(cross_protocol(run))
    print("\nALL HTTP+SSE TESTS PASSED")


main()
