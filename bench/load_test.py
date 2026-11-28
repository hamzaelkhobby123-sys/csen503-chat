"""Usage: python bench/load_test.py <clients> <msgs_per_client> [delay_seconds]
Each client u<i> sends to u<i+1>. Latency = receive time - send time (same machine clock)."""
import asyncio, csv, json, statistics, sys, time, os
import websockets
from common import URL, msg


async def open_client(i, lat, sent, stats):
    ws = await websockets.connect(URL, max_queue=None)
    await ws.send(json.dumps({"v": 1, "type": "hello", "from": f"u{i}", "last_seq": 0}))
    seen = set()

    async def reader():
        try:
            async for raw in ws:
                e = json.loads(raw)
                if e["type"] == "ping":
                    await ws.send(json.dumps({"v": 1, "type": "pong"}))
                elif e["type"] == "ack":
                    stats["acks"] += 1
                elif e["type"] == "msg":
                    if e["id"] in seen:
                        stats["dups"] += 1
                        continue
                    seen.add(e["id"])
                    stats["last_rx"] = time.perf_counter()
                    lat.append((stats["last_rx"] - sent[e["id"]]) * 1000)
        except Exception:
            pass

    asyncio.create_task(reader())
    return ws


async def sender(i, n, m, delay, ws, sent):
    for k in range(m):
        e = msg(f"u{i}", f"u{(i + 1) % n}", f"m{k}")
        sent[e["id"]] = time.perf_counter()
        await ws.send(json.dumps(e))
        await asyncio.sleep(delay)


async def main(n, m, delay):
    lat, sent, stats = [], {}, {"acks": 0, "dups": 0, "last_rx": None}
    clients = [await open_client(i, lat, sent, stats) for i in range(n)]
    await asyncio.sleep(0.5)                         # let every hello finish

    t0 = time.perf_counter()
    await asyncio.gather(*(sender(i, n, m, delay, ws, sent) for i, ws in enumerate(clients)))
    total = n * m
    deadline = time.time() + 5
    while len(lat) < total and time.time() < deadline:
        await asyncio.sleep(0.1)

    elapsed = (stats["last_rx"] or time.perf_counter()) - t0
    row = {
        "clients": n, "sent": total, "received": len(lat), "acks": stats["acks"],
        "loss_pct": round(100 * (total - len(lat)) / total, 2),
        "dups": stats["dups"],
        "avg_ms": round(statistics.mean(lat), 2) if lat else None,
        "p95_ms": round(sorted(lat)[int(0.95 * len(lat)) - 1], 2) if lat else None,
        "msgs_per_sec": round(len(lat) / elapsed, 1) if elapsed > 0 else None,
    }
    print(row)
    path = os.path.join(os.path.dirname(__file__), "results.csv")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=row.keys())
        if new:
            w.writeheader()
        w.writerow(row)
    for ws in clients:
        await ws.close()

n = int(sys.argv[1]); m = int(sys.argv[2])
delay = float(sys.argv[3]) if len(sys.argv) > 3 else 0.01
asyncio.run(main(n, m, delay))