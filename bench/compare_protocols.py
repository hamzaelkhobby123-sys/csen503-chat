"""Protocol comparison: CMP over WebSocket vs JSON over HTTP+SSE vs TCP-CMD.

For each protocol, user A sends N messages one at a time to user B, and we measure
  * ack RTT       : A sends -> A receives the acknowledgement
  * delivery time : A sends -> B receives the message (both clients live in this
                    script, so one clock, no clock-sync problem)
  * bytes/message : bytes on the wire for one message, counted at the application
                    layer (+ WebSocket frame headers, computed from RFC 6455).
                    TCP/IP headers are the same for all three and left out.

Usage (server running, REQUIRE_AUTH off):
    python bench/compare_protocols.py                      # localhost
    python bench/compare_protocols.py --host 192.168.137.1 # from another laptop on the hotspot
    python bench/compare_protocols.py --write docs/REPORT_B.md   # fill the table in the report

Notes for the report:
  * HTTP bytes use a minimal client (4 request headers). A real browser sends more
    (User-Agent, Cookie, Accept...), so real HTTP overhead is higher than shown.
  * Latency on localhost measures software cost only. Run it from a second laptop
    over Wi-Fi to include the network.
"""
import argparse
import asyncio
import json
import statistics
import sys
import time
import uuid

import websockets


# ---------------------------------------------------------------- results
class Result:
    def __init__(self):
        self.ack, self.deliver = [], []
        self.up, self.ack_down, self.push_down = [], [], []

    def add(self, ack_s, deliver_s, up, ack_down, push_down):
        self.ack.append(ack_s * 1000)
        self.deliver.append(deliver_s * 1000)
        self.up.append(up)
        self.ack_down.append(ack_down)
        self.push_down.append(push_down)


def pct(values, p):
    s = sorted(values)
    return s[max(0, min(len(s) - 1, round(p / 100 * (len(s) - 1))))]


def ws_overhead(n, masked):
    """WebSocket frame header bytes for a payload of n bytes (RFC 6455)."""
    return 2 + (0 if n < 126 else 2 if n < 65536 else 8) + (4 if masked else 0)


def now():
    return time.perf_counter()


# ---------------------------------------------------------------- Protocol 1: CMP over WebSocket
async def _ws_wait(ws, prefix):
    while True:
        frame = await ws.recv()
        if frame == "PING":
            await ws.send("PONG")
        elif frame.startswith(prefix):
            return now(), frame


async def run_cmp(a, b, args):
    url = f"ws://{args.host}:{args.port}/ws"
    body = "x" * args.body
    res = Result()
    async with websockets.connect(url) as wa, websockets.connect(url) as wb:
        for ws, user in ((wa, a), (wb, b)):
            await ws.send(f"HELLO|1|{user}|0")
            await _ws_wait(ws, "SYNC|")
        for i in range(args.warmup + args.n):
            mid = str(uuid.uuid4())
            frame = f"MSG|{mid}|{a}|{b}|0|{int(time.time())}|{body}"
            t0 = now()
            await wa.send(frame)
            (t_ack, ack), (t_msg, push) = await asyncio.gather(
                _ws_wait(wa, f"ACK|{mid}|"), _ws_wait(wb, f"MSG|{mid}|"))
            if i >= args.warmup:
                sizes = [len(x.encode()) for x in (frame, ack, push)]
                res.add(t_ack - t0, t_msg - t0,
                        sizes[0] + ws_overhead(sizes[0], True),
                        sizes[1] + ws_overhead(sizes[1], False),
                        sizes[2] + ws_overhead(sizes[2], False))
    return res


# ---------------------------------------------------------------- Protocol 3: TCP-CMD
async def _tcp_wait_ack(r, w, mid):
    while True:
        line = await r.readline()
        if line.startswith(b"* PING"):
            w.write(b"PONG\r\n")
        elif line.startswith(f"200 ACK {mid} ".encode()):
            return now(), len(line)


async def _tcp_wait_push(r, w, mid):
    while True:
        line = await r.readline()
        if line.startswith(b"* PING"):
            w.write(b"PONG\r\n")
        elif line.startswith(b"* MSG "):
            n = int(line.split()[-1])
            await r.readexactly(n + 2)
            if f" {mid} ".encode() in line:
                return now(), len(line) + n + 2


async def run_tcp(a, b, args):
    body = ("x" * args.body).encode()
    res = Result()
    conns = []
    for user in (a, b):
        r, w = await asyncio.open_connection(args.host, args.tcp_port)
        w.write(f"LOGIN {user} 0\r\n".encode())
        while not (await r.readline()).startswith(b"* SYNC"):
            pass
        conns.append((r, w))
    (ra, wa), (rb, wb) = conns
    for i in range(args.warmup + args.n):
        mid = str(uuid.uuid4())
        req = f"SEND {mid} {b} {len(body)}\r\n".encode() + body + b"\r\n"
        t0 = now()
        wa.write(req)
        (t_ack, ack_n), (t_msg, push_n) = await asyncio.gather(
            _tcp_wait_ack(ra, wa, mid), _tcp_wait_push(rb, wb, mid))
        if i >= args.warmup:
            res.add(t_ack - t0, t_msg - t0, len(req), ack_n, push_n)
    for _, w in conns:
        w.write(b"QUIT\r\n")
        w.close()
    return res


# ---------------------------------------------------------------- Protocol 2: JSON over HTTP + SSE
async def _read_headers(reader):
    total = 0
    status = await reader.readline()
    total += len(status)
    headers = {}
    while True:
        line = await reader.readline()
        total += len(line)
        if line in (b"\r\n", b"\n", b""):
            return status, headers, total
        k, _, v = line.decode().partition(":")
        headers[k.strip().lower()] = v.strip()


async def _read_chunk(reader):
    size_line = await reader.readline()
    size = int(size_line.strip().split(b";")[0], 16)
    data = await reader.readexactly(size + 2)
    return data[:-2].decode(), len(size_line) + size + 2


async def _http_post(reader, writer, host, port, payload):
    req = (f"POST /send HTTP/1.1\r\nHost: {host}:{port}\r\nContent-Type: application/json\r\n"
           f"Content-Length: {len(payload)}\r\n\r\n").encode() + payload
    writer.write(req)
    status, headers, n = await _read_headers(reader)
    length = int(headers.get("content-length", 0))
    await reader.readexactly(length)
    assert b" 200 " in status, status
    return now(), len(req), n + length


async def _sse_wait(reader, mid):
    while True:
        text, nbytes = await _read_chunk(reader)
        if "event: msg" in text and mid in text:
            return now(), nbytes


async def run_http(a, b, args):
    body = "x" * args.body
    res = Result()
    rs, ws_ = await asyncio.open_connection(args.host, args.port)         # recipient's SSE stream
    ws_.write((f"GET /events?user={b} HTTP/1.1\r\nHost: {args.host}:{args.port}\r\n"
               f"Accept: text/event-stream\r\n\r\n").encode())
    await _read_headers(rs)
    while "event: sync" not in (await _read_chunk(rs))[0]:
        pass
    rp, wp = await asyncio.open_connection(args.host, args.port)          # sender, keep-alive
    for i in range(args.warmup + args.n):
        mid = str(uuid.uuid4())
        payload = json.dumps({"v": 1, "type": "msg", "id": mid, "from": a, "to": b,
                              "body": body, "ts": int(time.time())},
                             separators=(",", ":")).encode()
        t0 = now()
        (t_ack, up, ack_n), (t_msg, push_n) = await asyncio.gather(
            _http_post(rp, wp, args.host, args.port, payload), _sse_wait(rs, mid))
        if i >= args.warmup:
            res.add(t_ack - t0, t_msg - t0, up, ack_n, push_n)
    for w in (ws_, wp):
        w.close()
    return res


# ---------------------------------------------------------------- report
RUNNERS = {"cmp": ("CMP / WebSocket", run_cmp),
           "http": ("JSON / HTTP + SSE", run_http),
           "tcp": ("TCP-CMD / raw TCP", run_tcp)}


def table(results, args):
    head = ("| Protocol | ack RTT median (ms) | ack RTT p95 | delivery median (ms) | delivery p95 "
            "| bytes up | bytes ack | bytes push | bytes total / message |\n"
            "|---|---|---|---|---|---|---|---|---|\n")
    rows = []
    for key, res in results.items():
        up, ack, push = (statistics.mean(x) for x in (res.up, res.ack_down, res.push_down))
        rows.append(f"| {RUNNERS[key][0]} | {statistics.median(res.ack):.2f} | {pct(res.ack, 95):.2f} "
                    f"| {statistics.median(res.deliver):.2f} | {pct(res.deliver, 95):.2f} "
                    f"| {up:.0f} | {ack:.0f} | {push:.0f} | {up + ack + push:.0f} |")
    note = (f"\n*{args.n} messages per protocol after {args.warmup} warm-up, body {args.body} bytes, "
            f"server {args.host}, measured {time.strftime('%Y-%m-%d %H:%M')}. "
            "Bytes = application layer + WebSocket frame headers; HTTP uses a minimal "
            "4-header client, browsers send more.*\n")
    return head + "\n".join(rows) + "\n" + note


def write_report(path, text):
    start, end = "<!-- BENCH:START -->", "<!-- BENCH:END -->"
    content = open(path, encoding="utf-8").read()
    if start not in content or end not in content:
        sys.exit(f"markers {start} / {end} not found in {path}")
    before, rest = content.split(start, 1)
    after = rest.split(end, 1)[1]
    open(path, "w", encoding="utf-8").write(f"{before}{start}\n{text}\n{end}{after}")
    print(f"table written to {path}")


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=8000, help="web server (WebSocket + HTTP)")
    ap.add_argument("--tcp-port", type=int, default=9000)
    ap.add_argument("-n", type=int, default=300, help="measured messages per protocol")
    ap.add_argument("--warmup", type=int, default=30)
    ap.add_argument("--body", type=int, default=20, help="message body size in bytes")
    ap.add_argument("--only", default="cmp,http,tcp", help="comma list of: cmp,http,tcp")
    ap.add_argument("--write", metavar="REPORT.md", help="fill the BENCH markers in this file")
    args = ap.parse_args()

    run = uuid.uuid4().hex[:6]
    results = {}
    for key in args.only.split(","):
        name, runner = RUNNERS[key]
        print(f"running {name} ...", flush=True)
        try:
            results[key] = await runner(f"benchA{run}{key}", f"benchB{run}{key}", args)
        except (ConnectionError, OSError) as e:
            sys.exit(f"cannot reach the server for {name}: {e}")
    out = table(results, args)
    print("\n" + out)
    if args.write:
        write_report(args.write, out)


asyncio.run(main())
