import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .core.conn_manager import Conn
from .core.router import handle_incoming, manager, safe_send, error
from .protocols.ws_cmp import router as cmp_router

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("main")

HEARTBEAT_INTERVAL = 15     # seconds between pings
IDLE_TIMEOUT = 30           # close connections silent for this long


async def heartbeat_loop():
    """Ping everyone; drop connections that went silent (e.g. phone Wi-Fi off)."""
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        now = time.time()
        for conn in manager.all_conns():
            if now - conn.last_seen > IDLE_TIMEOUT:
                log.info("closing idle connection for %s", conn.user_id)
                manager.remove(conn)
                await conn.close()
            else:
                await safe_send(conn, {"v": 1, "type": "ping"})


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(heartbeat_loop())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)
app.include_router(cmp_router)


@app.get("/health")
def health():
    return {"status": "ok", "connections": manager.count()}


@app.websocket("/ws/json")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    conn = Conn(ws)
    try:
        while True:
            try:
                env = await ws.receive_json()
            except ValueError:                        # malformed JSON: reply, don't crash
                await safe_send(conn, error("BAD_FORMAT", "invalid JSON"))
                continue
            conn.last_seen = time.time()
            await handle_incoming(env, conn)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.warning("connection error: %s", e)
    finally:
        manager.remove(conn)                          # ALWAYS clean the registry