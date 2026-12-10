"""Group fan-out vs group size (Member D). Needs the server running with SqliteStore.
Run: python bench/bench_groups_d.py [sizes] [msgs]     e.g.  python bench/bench_groups_d.py 2,5,10,25,50 30
For each size: register users, create a group, connect every member, send `msgs`
messages; fan-out time = last member's receive time - send time (same machine clock)."""
import asyncio, json, os, statistics, sys, time, urllib.request, uuid

sys.path.insert(0, os.path.dirname(__file__))
from common import connect, msg

from urllib.parse import urlparse
from common import URL
_u = urlparse(URL)                      # same host/port as the other tests
BASE = f"http://{_u.hostname}:{_u.port or 80}"
SIZES = [int(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "2,5,10,25,50").split(",")]
MSGS = int(sys.argv[2]) if len(sys.argv) > 2 else 30


def post(path, body, token=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


async def bench(size):
    run = uuid.uuid4().hex[:6]
    users = [f"g{size}_{i}_{run}" for i in range(size)]
    for u in users:
        post("/register", {"username": u, "password": "pw1234"})
    token = post("/login", {"username": users[0], "password": "pw1234"})["token"]
    group = post("/groups", {"name": f"bench{size}", "members": users[1:]}, token)
    conns = [(await connect(u))[0] for u in users]
    times = []
    for _ in range(MSGS):
        m = msg(users[0], group["to"], "x" * 50)
        pending = set(range(1, size))
        t0 = time.perf_counter()
        await conns[0].send(json.dumps(m))

        async def wait(i):
            while True:
                e = json.loads(await conns[i].recv())
                if e.get("id") == m["id"] and e["type"] == "msg":
                    return
        await asyncio.gather(*(wait(i) for i in pending))
        times.append((time.perf_counter() - t0) * 1000)
        while True:                                  # drain sender's ack
            e = json.loads(await conns[0].recv())
            if e["type"] == "ack":
                break
    for c in conns:
        await c.close()
    times.sort()
    print(f"group size {size:>3}: fan-out to {size-1:>2} members   median {statistics.median(times):6.2f} ms   "
          f"p95 {times[int(.95*len(times))]:6.2f} ms   per member {statistics.median(times)/(size-1):5.3f} ms")


async def main():
    for s in SIZES:
        await bench(s)

asyncio.run(main())
