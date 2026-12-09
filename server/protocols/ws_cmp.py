"""Protocol 1 adapter: CMP text frames over WebSocket at /ws.

Same job as the JSON endpoint /ws/json in server/main.py, but the wire format
is CMP. Every frame is decoded to the canonical envelope and handed to the
core's handle_incoming(); everything the core sends is encoded back to CMP.
"""
import asyncio
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..core.conn_manager import Conn
from ..core.router import error, handle_incoming, manager, safe_send
from .codec_cmp import ProtocolError, decode, encode

log = logging.getLogger("ws_cmp")
router = APIRouter()

HELLO_TIMEOUT = 10        # seconds a new connection has to send HELLO


class CmpConn(Conn):
    """A Conn that speaks CMP: same interface the core expects, text on the wire."""

    async def send(self, env):
        try:
            frame = encode(env)
        except ValueError as e:
            # This envelope cannot be written in CMP (for example a '|' in a user
            # name that came from another protocol). Drop it. Do not kill the socket.
            log.warning("cannot encode for CMP, dropped: %s", e)
            return
        # Timeout so one slow client cannot stall everyone else.
        await asyncio.wait_for(self.ws.send_text(frame), timeout=5)


@router.websocket("/ws")
async def ws_cmp(ws: WebSocket):
    await ws.accept()
    conn = CmpConn(ws)
    hello_deadline = time.time() + HELLO_TIMEOUT
    try:
        while True:
            # Before HELLO the client has a fixed deadline; after it, no limit
            # (the heartbeat in main.py drops silent clients).
            wait = None if conn.user_id else max(0.1, hello_deadline - time.time())
            try:
                frame = await asyncio.wait_for(ws.receive_text(), wait)
            except asyncio.TimeoutError:          # no HELLO in time: hang up
                log.info("no HELLO within %ss, closing", HELLO_TIMEOUT)
                break
            except KeyError:                      # a binary frame arrived
                await safe_send(conn, error("BAD_FORMAT", "text frames only"))
                continue
            conn.last_seen = time.time()
            try:
                env = decode(frame)
            except ProtocolError as e:            # malformed frame: reply, never crash
                await safe_send(conn, error(e.code, e.detail))
                continue
            await handle_incoming(env, conn)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.warning("connection error: %s", e)
    finally:
        manager.remove(conn)                      # ALWAYS clean the registry
        await conn.close()
