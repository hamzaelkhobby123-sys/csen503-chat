"""Message router: validate -> store -> ack -> deliver. Replay on hello."""
import logging

from .conn_manager import ConnectionManager
from .store_memory import MemoryStore
log = logging.getLogger("router")

manager = ConnectionManager()
store = MemoryStore()      # D swaps this for the SQLite store later

MAX_BODY = 4000


def error(code, detail=""):
    return {"v": 1, "type": "error", "code": code, "detail": detail}


async def safe_send(conn, env):
    """Send to one connection; a dead socket is cleaned up, never raised."""
    try:
        await conn.send(env)
    except Exception as e:
        log.info("send failed for %s: %s", conn.user_id, e)
        manager.remove(conn)
        await conn.close()


async def handle_incoming(env, conn):
    if not isinstance(env, dict) or not isinstance(env.get("type"), str):
        await safe_send(conn, error("BAD_FORMAT", "envelope must be an object with a type"))
        return

    t = env["type"]
    if t == "hello":
        await on_hello(env, conn)
    elif t == "msg":
        await on_msg(env, conn)
    elif t == "ping":
        await safe_send(conn, {"v": 1, "type": "pong"})
    elif t == "pong":
        pass        # last_seen is already refreshed by the endpoint
    else:
        await safe_send(conn, error("UNKNOWN_TYPE", t))


async def on_hello(env, conn):
    user = env.get("from")
    if not isinstance(user, str) or not user:
        await safe_send(conn, error("BAD_FORMAT", "hello needs 'from'"))
        return
    conn.user_id = user                       # D adds token validation later
    manager.add(user, conn)

    last_seq = env.get("last_seq", 0)
    if not isinstance(last_seq, int) or last_seq < 0 or last_seq > store.last_seq():
        last_seq = 0          # unknown or stale cursor: replay everything, clients dedup by id
    for m in store.get_messages_since(user, last_seq):    # replay
        await safe_send(conn, m)
    await safe_send(conn, {"v": 1, "type": "sync", "up_to": store.last_seq()})

async def on_msg(env, conn):
    if conn.user_id is None:
        await safe_send(conn, error("UNAUTHORIZED", "send hello first"))
        return
    for f in ("id", "from", "to", "body"):
        if not isinstance(env.get(f), str) or not env[f]:
            await safe_send(conn, error("BAD_FORMAT", f"missing field {f}"))
            return
    if env["from"] != conn.user_id:
        await safe_send(conn, error("UNAUTHORIZED", "from does not match hello"))
        return
    if len(env["body"]) > MAX_BODY:
        await safe_send(conn, error("TOO_LARGE"))
        return

    stored, is_new = store.save_message(env)                       # 1. store FIRST
    await safe_send(conn, {"v": 1, "type": "ack",                  # 2. then ack
                           "id": stored["id"], "seq": stored["seq"]})
    if not is_new:
        return                                                     # 3. duplicate: re-ack only

    targets = set(store.resolve_recipients(stored["to"])) | {stored["from"]}
    for user in targets:                                           # 4. deliver to online devices
        for c in manager.conns_for(user):
            if c is not conn:                                      # sender gets the ack instead
                await safe_send(c, stored)