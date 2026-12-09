"""End-to-end test of Protocol 1 (CMP over WebSocket) against a RUNNING server.

1. Start the server:  python -m uvicorn server.main:app --host 0.0.0.0 --port 8000
2. In another terminal:  python bench/test_cmp_live.py
"""
import asyncio
import sys
import time
import uuid

import websockets

URL = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8000/ws"


async def expect(ws, prefix, timeout=3):
    """Read frames until one starts with `prefix` (skips heartbeat PINGs)."""
    end = time.time() + timeout
    while time.time() < end:
        frame = await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.time()))
        if frame == "PING":
            await ws.send("PONG")
            continue
        assert frame.startswith(prefix), f"expected {prefix!r}, got {frame!r}"
        return frame
    raise AssertionError(f"timeout waiting for {prefix!r}")


async def until_sync(ws, timeout=3):
    """Read (and ignore) replayed MSG frames until SYNC arrives."""
    end = time.time() + timeout
    while time.time() < end:
        frame = await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.time()))
        if frame.startswith("SYNC|"):
            return frame
        assert frame.startswith("MSG|") or frame == "PING", frame
    raise AssertionError("timeout waiting for SYNC")


async def silent(ws, seconds=0.6):
    """Assert that nothing (except PING) arrives for a short while."""
    try:
        frame = await asyncio.wait_for(ws.recv(), timeout=seconds)
        assert frame == "PING", f"unexpected frame {frame!r}"
    except asyncio.TimeoutError:
        pass


async def main():
    run = uuid.uuid4().hex[:6]
    a, b, c = f"alice{run}", f"bob.{run}", f"carol-{run}"   # dots/hyphens are valid (D's accounts)
    mid = str(uuid.uuid4())

    async with websockets.connect(URL) as wa, websockets.connect(URL) as wb:
        await wa.send(f"HELLO|1|{a}|0")
        await expect(wa, "SYNC|")
        await wb.send(f"HELLO|1|{b}|0")
        await expect(wb, "SYNC|")
        print("PASS hello + sync")

        await wa.send(f"MSG|{mid}|{a}|{b}|0|{int(time.time())}|hi | there")
        ack = await expect(wa, f"ACK|{mid}|")
        got = await expect(wb, f"MSG|{mid}|{a}|{b}|")
        assert got.endswith("|hi | there"), got
        print("PASS send, ack, delivery (body with '|' intact)")

        await wa.send(f"MSG|{mid}|{a}|{b}|0|{int(time.time())}|hi | there")
        assert await expect(wa, f"ACK|{mid}|") == ack
        await silent(wb)
        print("PASS duplicate id: re-acked, not delivered again")

        await wa.send("MSG|garbage")
        await expect(wa, "ERR|BAD_FORMAT|")
        await wa.send("WHAT|x")
        await expect(wa, "ERR|UNKNOWN_TYPE|")
        await wa.send(f"MSG|{uuid.uuid4()}|{a}|{b}|0|1|" + "x" * 4001)
        await expect(wa, "ERR|TOO_LARGE|")
        await wa.send(f"MSG|{uuid.uuid4()}|{a}|{b}|0|1|still alive")
        await expect(wa, "ACK|")
        print("PASS malformed input -> ERR, connection stays usable")

        await wa.send("PING")
        await expect(wa, "PONG")
        print("PASS ping/pong")

    mid2 = str(uuid.uuid4())
    async with websockets.connect(URL) as wa:
        await wa.send(f"HELLO|1|{a}|0")
        await until_sync(wa)           # own earlier messages are replayed first
        await wa.send(f"MSG|{mid2}|{a}|{c}|0|{int(time.time())}|while you were away")
        await expect(wa, f"ACK|{mid2}|")

    async with websockets.connect(URL) as wc:           # carol was offline
        await wc.send(f"HELLO|1|{c}|0")
        await expect(wc, f"MSG|{mid2}|{a}|{c}|")
        await expect(wc, "SYNC|")
        print("PASS offline replay on reconnect")

    # A connection that never sends HELLO must be closed by the server (~10 s).
    async with websockets.connect(URL) as silent_ws:
        start = time.time()
        try:
            while time.time() - start < 15:
                await asyncio.wait_for(silent_ws.recv(), timeout=15)
            raise AssertionError("server did not close the connection without HELLO")
        except websockets.ConnectionClosed:
            took = time.time() - start
            assert 8 <= took <= 14, f"closed after {took:.1f}s"
    print(f"PASS hello timeout (closed after {took:.0f}s)")

    print("\nALL CMP TESTS PASSED")


asyncio.run(main())
