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

