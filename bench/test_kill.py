import asyncio, json, urllib.request
from common import connect, recv, msg


def conns():
    return json.load(urllib.request.urlopen("http://127.0.0.1:8082/health"))["connections"]


async def main():
    alice, _ = await connect("alice")
    bob, _ = await connect("bob")
    carol, _ = await connect("carol")
    assert conns() == 3, conns()

    carol.transport.abort()              # abrupt death, no clean close
    await asyncio.sleep(1)
    assert conns() == 2, conns()
    print("PASS 4: dead client removed from registry")

    m = msg("alice", "bob", "still works")
    await alice.send(json.dumps(m))
    await recv(alice)                    # ack
    got = await recv(bob)
    assert got["id"] == m["id"]
    print("PASS 5: other clients unaffected")

    m2 = msg("alice", "carol", "for carol")      # recipient is dead/offline
    await alice.send(json.dumps(m2))
    ack = await recv(alice)
    assert ack["type"] == "ack"
    carol, missed = await connect("carol")
    assert any(x["id"] == m2["id"] for x in missed)
    print("PASS 6: message to dead client stored and replayed on reconnect")

    for w in (alice, bob, carol):
        await w.close()

asyncio.run(main())
