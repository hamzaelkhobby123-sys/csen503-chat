import asyncio, websockets

async def main():
    async with websockets.connect("ws://localhost:8000/ws") as ws:
        await ws.send("hello")
        print(await ws.recv())   # expect: echo: hello

asyncio.run(main())