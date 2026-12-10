import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from .core.conn_manager import Conn
from .core.router import handle_incoming, manager, safe_send, error
from .storage.api import router as storage_router      # D: /register /login /history /groups
from .metrics.api import router as metrics_router      # D: /metrics, /metrics/live
from .metrics.metrics import MetricsMiddleware
from .http_api import router as http_router            # C: /send /sync /events (+ older duplicates)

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
app.add_middleware(MetricsMiddleware)                  # D: counts frames/bytes per protocol
# D's routers come FIRST so their versions win on the duplicated paths
# (/register, /login, /history, /groups, /metrics).
app.include_router(storage_router)
app.include_router(metrics_router)
app.include_router(http_router)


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
                limit = None if conn.user_id else 10     # 10 s to say hello
                env = await asyncio.wait_for(ws.receive_json(), limit)
            except ValueError:                           # malformed JSON: reply, don't crash
                await safe_send(conn, error("BAD_FORMAT", "invalid JSON"))
                continue
            except asyncio.TimeoutError:                 # never said hello: give up on it
                break
            conn.last_seen = time.time()
            await handle_incoming(env, conn)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.warning("connection error: %s", e)
    finally:
        manager.remove(conn)                             # ALWAYS clean the registry
        await conn.close() 

CLIENT_DIR = Path(__file__).resolve().parent.parent / "client"
app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")                                      # also closes the timed-out socket