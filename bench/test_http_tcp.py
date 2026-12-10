"""End-to-end test of Protocol 2 (JSON over HTTP + SSE) and Protocol 3 (TCP-CMD).

python bench/test_http_tcp.py [http_port] [tcp_port]     (server already running,
REQUIRE_AUTH off; bench/run_all.py starts a fresh one). Standard library only.
"""
import asyncio, json, sys, time

HP = int(sys.argv[1]) if len(sys.argv) > 1 else 8082
TP = int(sys.argv[2]) if len(sys.argv) > 2 else 9000
results = []

def check(name, ok):
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name)

async def line(r, t=3):
    return (await asyncio.wait_for(r.readline(), t)).decode().rstrip("\r\n")

async def push(r, t=3):
    """Read one '* MSG ...' push: returns (header fields, body)."""
    head = await line(r, t)
    parts = head.split()
    body = (await asyncio.wait_for(r.readexactly(int(parts[-1]) + 2), t))[:-2].decode()
    return parts, body

async def login(user):
    r, w = await asyncio.open_connection("127.0.0.1", TP)
    w.write(f"LOGIN {user} 0\r\n".encode()); await w.drain()
    while not (await line(r)).startswith("* SYNC"):
        pass
    return r, w

def send_cmd(mid, to, body):
    b = body.encode()
    return f"SEND {mid} {to} {len(b)}\r\n".encode() + b + b"\r\n"

async def http(method, path, body=None, headers=None):
    """Tiny HTTP/1.1 client: returns (status, parsed JSON or text)."""
    r, w = await asyncio.open_connection("127.0.0.1", HP)
    data = json.dumps(body).encode() if body is not None else b""
    head = f"{method} {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
    if body is not None:
        head += f"Content-Type: application/json\r\nContent-Length: {len(data)}\r\n"
    for k, v in (headers or {}).items():
        head += f"{k}: {v}\r\n"
    w.write(head.encode() + b"\r\n" + data); await w.drain()
    raw = await r.read(); w.close()
    h, _, payload = raw.partition(b"\r\n\r\n")
    status = int(h.split()[1])
    if b"transfer-encoding: chunked" in h.lower():
        out, rest = b"", payload
        while rest:
            size, _, rest = rest.partition(b"\r\n")
            n = int(size, 16)
            if n == 0: break
            out, rest = out + rest[:n], rest[n + 2:]
        payload = out
    try: return status, json.loads(payload)
    except Exception: return status, payload.decode(errors="replace")

async def sse(user, out, stop, last_id=None):
    """Open /events; append ('msg', id, envelope) for each 'msg' event until stop is set."""
    r, w = await asyncio.open_connection("127.0.0.1", HP)
    head = f"GET /events?user={user} HTTP/1.1\r\nHost: x\r\nAccept: text/event-stream\r\n"
    if last_id: head += f"Last-Event-ID: {last_id}\r\n"
    w.write((head + "\r\n").encode()); await w.drain()
    ev = {}
    try:
        while not stop.is_set():
            try: ln = await asyncio.wait_for(r.readline(), 0.3)
            except asyncio.TimeoutError: continue
            if not ln: break
            ln = ln.decode().strip()
            if ln.startswith("HTTP/1.1"): out.append(("status", int(ln.split()[1])))
            elif ln.startswith("id: "): ev["id"] = ln[4:]
            elif ln.startswith("event: "): ev["event"] = ln[7:]
            elif ln.startswith("data: "):
                env = json.loads(ln[6:])
                if ev.get("event") == "msg" and env.get("type") == "msg":
                    out.append(("msg", ev.get("id"), env))
                ev = {}
    finally:
        w.close()

async def main():
    ra, wa = await login("ta_alice")
    rb, wb = await login("ta_bob")
    mid = "aaaaaaaa-0001"
    wa.write(send_cmd(mid, "ta_bob", "hi\r\nwith a line break")); await wa.drain()
    ack = await line(ra); parts, body = await push(rb)
    seq = int(ack.split()[3])
    check("TCP-CMD: SEND answered with '200 ACK <id> <seq>'", ack.startswith(f"200 ACK {mid} "))
    check("TCP-CMD: delivered to the other client, body with line break intact", body == "hi\r\nwith a line break" and parts[2] == mid)
    wa.write(send_cmd(mid, "ta_bob", "hi\r\nwith a line break")); await wa.drain()
    check("TCP-CMD: duplicate re-acked with the same seq", await line(ra) == ack)
    try: await push(rb, 0.5); dup = True
    except asyncio.TimeoutError: dup = False
    check("TCP-CMD: duplicate not delivered again", not dup)
    wa.write(b"GARBAGE x\r\n"); await wa.drain()
    check("TCP-CMD: unknown command answered with 400 ERR UNKNOWN_TYPE", (await line(ra)).startswith("400 ERR UNKNOWN_TYPE"))
    wa.write(b"PING\r\n"); await wa.drain()
    check("TCP-CMD: connection survives the error (PING -> * PONG)", await line(ra) == "* PONG")
    wa.write(b"SEND bad id 5\r\n"); await wa.drain()
    check("TCP-CMD: bad SEND arguments answered with 400 ERR", (await line(ra)).startswith("400 ERR BAD_FORMAT"))

    st, ackj = await http("POST", "/send", {"id": "bbbbbbbb-0002", "from": "ta_alice", "to": "ta_bob", "body": "via http"})
    check("HTTP /send returns the ack envelope", st == 200 and ackj.get("type") == "ack" and ackj.get("id") == "bbbbbbbb-0002")
    parts, body = await push(rb)
    check("HTTP -> TCP-CMD cross-protocol delivery", body == "via http")
    st, again = await http("POST", "/send", {"id": "bbbbbbbb-0002", "from": "ta_alice", "to": "ta_bob", "body": "via http"})
    check("HTTP duplicate re-acked with the same seq", st == 200 and again == ackj)
    st, _ = await http("POST", "/send", {"id": "cccccccc-0003", "from": "ta_alice", "to": "ta_bob", "body": "x" * 4001})
    check("HTTP oversized body -> 413", st == 413)
    st, arr = await http("GET", f"/sync?user=ta_bob&since={seq}")
    check("HTTP /sync returns an array of newer envelopes", st == 200 and [m["body"] for m in arr] == ["via http"])

    out, stop = [], asyncio.Event()
    t = asyncio.create_task(sse("ta_bob", out, stop)); await asyncio.sleep(0.8)
    check("SSE: stream opens (200) and replays earlier messages",
          ("status", 200) in out and [m[2]["body"] for m in out if m[0] == "msg"] == ["hi\r\nwith a line break", "via http"])
    wa.write(send_cmd("dddddddd-0004", "ta_bob", "live")); await wa.drain(); await line(ra)
    await asyncio.sleep(0.6)
    live = [m for m in out if m[0] == "msg" and m[2]["body"] == "live"]
    check("TCP-CMD -> SSE live delivery, SSE id = seq", len(live) == 1 and live[0][1] == str(live[0][2]["seq"]))
    last_before_live = [m for m in out if m[0] == "msg" and m[2]["body"] == "via http"][0][1]
    stop.set(); await t

    out2, stop2 = [], asyncio.Event()
    t2 = asyncio.create_task(sse("ta_bob", out2, stop2, last_id=last_before_live)); await asyncio.sleep(0.8)
    check("SSE: Last-Event-ID replays only newer messages", [m[2]["body"] for m in out2 if m[0] == "msg"] == ["live"])
    stop2.set(); await t2

    r3, w3 = await asyncio.open_connection("127.0.0.1", TP)
    w3.write(b"SEND eeeeeeee-0005 ta_bob 99999\r\n"); await w3.drain()
    check("TCP-CMD: absurd body length answered with 413", (await line(r3)).startswith("413 ERR TOO_LARGE"))
    w3.close()
    t0 = time.time(); r4, w4 = await asyncio.open_connection("127.0.0.1", TP)
    eof = await r4.read()
    check("TCP-CMD: client that never sends LOGIN is closed after about 10 s", 9 <= time.time() - t0 <= 13 and eof == b"")
    w4.close()
    wa.write(b"QUIT\r\n"); await wa.drain(); wb.close()
    await asyncio.sleep(1.5)
    st, h = await http("GET", "/health")
    check(f"cleanup: no connection left after all clients left ({h.get('connections')})", h.get("connections") == 0)

asyncio.run(main())
bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)}/{len(results)} checks passed")
sys.exit(1 if bad else 0)
