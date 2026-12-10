import asyncio, json, urllib.request
import websockets
from common import URL


def conns():
    return json.load(urllib.request.urlopen("http://127.0.0.1:8082/health"))["connections"]


async def main():
    ws = await websockets.connect(URL)          # connect, never send hello
    try:
        await asyncio.wait_for(ws.recv(), 15)
        raise AssertionError("expected the server to close the connection")
    except websockets.ConnectionClosed:
        pass
    assert conns() == 0, conns()
    print("PASS 11: connection that never says hello is closed after ~10 s")

asyncio.run(main())
