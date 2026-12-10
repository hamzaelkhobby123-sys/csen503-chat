import asyncio, json
import websockets
from common import URL, recv, connect, msg


async def expect(ws, frame, code):
    raw = frame if isinstance(frame, str) else json.dumps(frame)
    await ws.send(raw)
    r = await recv(ws)
    assert r["type"] == "error" and r["code"] == code, (frame, r)


async def main():
    ws = await websockets.connect(URL)                      # before hello
    await expect(ws, msg("alice", "bob", "x"), "UNAUTHORIZED")
    await expect(ws, "not json{{", "BAD_FORMAT")
    await expect(ws, [1, 2, 3], "BAD_FORMAT")
    await expect(ws, {"v": 1}, "BAD_FORMAT")
    await expect(ws, {"v": 1, "type": "banana"}, "UNKNOWN_TYPE")
    await expect(ws, {"v": 1, "type": "hello"}, "BAD_FORMAT")
    await ws.close()
    print("PASS 8: bad frames before hello get error replies")

    ws, _ = await connect("alice")                          # after hello
    await expect(ws, msg("mallory", "bob", "x"), "UNAUTHORIZED")
    await expect(ws, msg("alice", "bob", "x" * 4001), "TOO_LARGE")
    bad = msg("alice", "bob", "x")
    del bad["id"]
    await expect(ws, bad, "BAD_FORMAT")
    await ws.send(json.dumps({"v": 1, "type": "ping"}))     # connection still alive
    assert (await recv(ws))["type"] == "pong"
    print("PASS 9: bad messages rejected, connection survives")
    await ws.close()

asyncio.run(main())