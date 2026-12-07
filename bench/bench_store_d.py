"""In-process store benchmark (Member D): in-memory vs SQLite, no network.
Run: python bench/bench_store_d.py [messages]
Measures save_message cost (store-before-ack is on every message's critical path)
and get_messages_since cost (replay on reconnect)."""
import os, statistics, sys, tempfile, time, uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server.core.store_memory import MemoryStore
from server.storage.sqlite_store import SqliteStore

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
USERS = [f"u{i}" for i in range(50)]


def run(name, store):
    saves = []
    for i in range(N):
        env = {"v": 1, "type": "msg", "id": str(uuid.uuid4()), "from": USERS[i % 50],
               "to": USERS[(i + 1) % 50], "seq": None, "ts": 1, "body": "hello " * 5}
        t = time.perf_counter(); store.save_message(env); saves.append(time.perf_counter() - t)
    replays = []
    for u in USERS[:20]:
        t = time.perf_counter(); n = len(store.get_messages_since(u, 0)); replays.append(time.perf_counter() - t)
    t = time.perf_counter(); store.save_message(env); dup = time.perf_counter() - t   # retry path
    saves.sort()
    print(f"{name:<22} save median {statistics.median(saves)*1e6:7.1f} us   p95 {saves[int(.95*N)]*1e6:7.1f} us   "
          f"{N/sum(saves):8.0f} msg/s   replay of {n} msgs {statistics.median(replays)*1e3:6.2f} ms   "
          f"duplicate {dup*1e6:6.1f} us")


print(f"{N} messages, 50 users")
run("MemoryStore", MemoryStore())
run("SqliteStore :memory:", SqliteStore())
run("SqliteStore file (WAL)", SqliteStore(os.path.join(tempfile.mkdtemp(), "bench.db")))
