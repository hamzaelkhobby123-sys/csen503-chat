"""End-to-end test for D's HTTP API and group fan-out. Needs the server running.
Run: python bench/test_api_d.py
The group fan-out part runs only once the router uses SqliteStore (Phase 2 step 2)."""
import asyncio, json, os, sys, urllib.error, urllib.request, uuid

sys.path.insert(0, os.path.dirname(__file__))
from common import connect, msg, recv

from urllib.parse import urlparse
from common import URL
_u = urlparse(URL)                      # same host/port as the other tests
BASE = f"http://{_u.hostname}:{_u.port or 80}"
RUN = uuid.uuid4().hex[:6]                     # fresh usernames each run, no reset needed


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


A, B, C = f"alice_{RUN}", f"bob_{RUN}", f"carol_{RUN}"
for u in (A, B, C):
    assert call("POST", "/register", {"username": u, "password": "pw1234"})[0] == 201
assert call("POST", "/register", {"username": A, "password": "x1234"})[0] == 409
assert call("POST", "/register", {"username": "group:1", "password": "pw1234"})[0] == 400
assert call("POST", "/login", {"username": A, "password": "wrong"})[0] == 401
tok = {u: call("POST", "/login", {"username": u, "password": "pw1234"})[1]["token"] for u in (A, B, C)}
assert call("GET", "/me", token=tok[A])[1]["username"] == A
assert call("GET", "/me")[0] == 401 and call("GET", "/me", token="forged")[0] == 401
assert {A, B, C} <= set(call("GET", "/users", token=tok[A])[1])
print("PASS: /register, /login, token auth (401 without a valid token)")

st, g = call("POST", "/groups", {"name": "team", "members": [B]}, tok[A])
assert st == 201 and g["members"] == sorted([A, B])
assert call("POST", "/groups", {"name": "x", "members": ["ghost_" + RUN]}, tok[A])[0] == 400
assert [x["id"] for x in call("GET", "/groups", token=tok[B])[1]] == [g["id"]]
assert call("GET", f"/groups/{g['id']}", token=tok[C])[0] == 404          # not a member
assert call("DELETE", f"/groups/{g['id']}/members/{A}", token=tok[B])[0] == 403
assert C in call("POST", f"/groups/{g['id']}/members", {"username": C}, tok[B])[1]["members"]
assert call("DELETE", f"/groups/{g['id']}/members/{C}", token=tok[C])[1] == {"left": g["id"]}
assert call("GET", f"/history?with={g['to']}", token=tok[C])[0] == 404
print("PASS: /groups create, list, add, leave, owner-only remove, members-only access")

metrics = call("GET", "/metrics")[1]
assert "per_protocol" in metrics and "uptime_s" in metrics
print("PASS: /metrics")


async def ws_part():
    wa, _ = await connect(A); wb, _ = await connect(B); wc, _ = await connect(C)
    # direct message -> history
    m1 = msg(A, B, "hi bob")
    await wa.send(json.dumps(m1))
    ack = await recv(wa); got = await recv(wb)
    assert ack["type"] == "ack" and got["id"] == m1["id"]
    # group message -> both members, not carol
    m2 = msg(A, g["to"], "hi team")
    await wa.send(json.dumps(m2))
    assert (await recv(wa))["type"] == "ack"
    assert (await recv(wb))["id"] == m2["id"]
    try:
        await recv(wc, timeout=1); raise AssertionError("non-member got the group message")
    except asyncio.TimeoutError:
        pass
    for w in (wa, wb, wc):
        await w.close()
    h = call("GET", f"/history?with={B}", token=tok[A])[1]
    assert [x["id"] for x in h] == [m1["id"]]
    h = call("GET", f"/history?with={g['to']}", token=tok[B])[1]
    assert [x["id"] for x in h] == [m2["id"]]
    # offline member replays group messages on reconnect
    m3 = msg(A, g["to"], "while bob was away")
    wa, _ = await connect(A); await wa.send(json.dumps(m3)); await recv(wa); await wa.close()
    wb, missed = await connect(B, last_seq=h[-1]["seq"])
    assert [x["id"] for x in missed] == [m3["id"]]
    await wb.close()
    print("PASS: WS direct + group fan-out, /history, offline group replay")


if call("GET", "/metrics")[1].get("store"):
    asyncio.run(ws_part())
else:
    print("SKIP: group fan-out over WS (router still uses MemoryStore; A swaps in SqliteStore)")
print("ALL D API TESTS PASSED")
