import asyncio, json, urllib.request
import websockets
from common import URL


def conns():
    return json.load(urllib.request.urlopen("http://127.0.0.1:8082/health"))["connections"]


async def main():
    ws = await websockets.connect(URL)
    await ws.send(json.dumps({"v": 1, "type": "hello", "from": "ghost", "last_seq": 0}))
    await asyncio.sleep(1)
    assert conns() == 1, conns()
    print("connected; staying silent for 55 s (never answering pings)...")
    await asyncio.sleep(55)
    assert conns() == 0, conns()
    print("PASS 10: silent connection dropped by the heartbeat")

asyncio.run(main())

