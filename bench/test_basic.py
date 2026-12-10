import asyncio, json, time, uuid
import websockets

URL = "ws://127.0.0.1:8082/ws/json"


async def recv(ws, timeout=3):
    """Receive one non-ping frame (answers pings)."""
    while True:
        m = json.loads(await asyncio.wait_for(ws.recv(), timeout))
        if m["type"] == "ping":
            await ws.send(json.dumps({"v": 1, "type": "pong"}))
            continue
        return m


async def connect(user, last_seq=0):
    ws = await websockets.connect(URL)
    await ws.send(json.dumps({"v": 1, "type": "hello", "from": user, "last_seq": last_seq}))
    missed = []
    while True:
        m = await recv(ws)
        if m["type"] == "sync":
            return ws, missed
        missed.append(m)


def msg(frm, to, body, id=None):
    return {"v": 1, "type": "msg", "id": id or str(uuid.uuid4()),
            "from": frm, "to": to, "seq": None, "ts": int(time.time()), "body": body}


async def main():
    alice, _ = await connect("alice")
    bob, _ = await connect("bob")

    # Test 1: delivery + ack
    m1 = msg("alice", "bob", "hi")
    await alice.send(json.dumps(m1))
    ack = await recv(alice)
    assert ack["type"] == "ack" and ack["id"] == m1["id"], ack
    got = await recv(bob)
    assert got["id"] == m1["id"] and got["seq"] == ack["seq"], got
    print("PASS 1: delivered and acked")

    # Test 2: duplicate retry -> same ack, no second delivery
    await alice.send(json.dumps(m1))
    ack2 = await recv(alice)
    assert ack2["seq"] == ack["seq"], ack2
    try:
        await recv(bob, timeout=1)
        raise AssertionError("duplicate was delivered!")
    except asyncio.TimeoutError:
        pass
    print("PASS 2: duplicate ignored")

    # Test 3: offline replay
    last = got["seq"]
    await bob.close()
    ids = []
    for i in range(3):
        m = msg("alice", "bob", f"offline {i}")
        ids.append(m["id"])
        await alice.send(json.dumps(m))
        await recv(alice)                                    # ack
    bob, missed = await connect("bob", last_seq=last)
    assert [m["id"] for m in missed] == ids, missed
    print("PASS 3: offline messages replayed in order")

    await alice.close()
    await bob.close()

asyncio.run(main())
