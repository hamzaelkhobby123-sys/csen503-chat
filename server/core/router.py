
"""Message router: validate -> store -> ack -> deliver. Replay on hello."""

import logging
import os

from .conn_manager import ConnectionManager
from .store_memory import MemoryStore
from ..storage.sqlite_store import SQLiteStore
from .groups import resolve

log = logging.getLogger("router")

manager = ConnectionManager()
# SQLite is opt-in for backwards compatibility; set CHAT_STORE=sqlite.
# CHAT_DB_PATH may specify a persistent file location.
if os.getenv("CHAT_STORE", "memory").lower() == "sqlite":
    store = SQLiteStore(os.getenv("CHAT_DB_PATH", "chat_messages.sqlite3"))
else:
    store = MemoryStore()

MAX_BODY = 4000


def error(code, detail=""):
    return {
        "v": 1,
        "type": "error",
        "code": code,
        "detail": detail
    }


async def safe_send(conn, env):
    """Send to one connection; remove dead sockets without raising."""
    try:
        await conn.send(env)
    except Exception as e:
        log.info("send failed for %s: %s", conn.user_id, e)
        manager.remove(conn)
        await conn.close()


async def handle_incoming(env, conn):
    if not isinstance(env, dict) or not isinstance(env.get("type"), str):
        await safe_send(
            conn,
            error("BAD_FORMAT", "envelope must be an object with a type")
        )
        return

    message_type = env["type"]

    if message_type == "hello":
        await on_hello(env, conn)

    elif message_type == "msg":
        await on_msg(env, conn)

    elif message_type == "ping":
        await safe_send(conn, {"v": 1, "type": "pong"})

    elif message_type == "pong":
        pass

    else:
        await safe_send(conn, error("UNKNOWN_TYPE", message_type))


async def on_hello(env, conn):
    """Register user and replay all stored messages for that user."""

    user = env.get("from")

    if not isinstance(user, str) or not user:
        await safe_send(conn, error("BAD_FORMAT", "hello needs 'from'"))
        return

    # last_seq is a client checkpoint. Invalid or absent checkpoints safely
    # fall back to zero so that history is replayed rather than skipped.
    checkpoint = env.get("last_seq", 0)
    if isinstance(checkpoint, bool) or not isinstance(checkpoint, int) or checkpoint < 0:
        await safe_send(conn, error("BAD_FORMAT", "hello last_seq must be a non-negative integer"))
        return

    conn.user_id = user
    manager.add(user, conn)

    # Replay only the user's relevant messages newer than its checkpoint.
    messages = store.get_messages_since(user, checkpoint)

    for message in messages:
        await safe_send(conn, message)

    # Notify the client that replay has completed.
    await safe_send(conn, {
        "v": 1,
        "type": "sync",
        "up_to": store.last_seq()
    })


async def on_msg(env, conn):
    """Validate, store, acknowledge, and deliver a message."""

    if conn.user_id is None:
        await safe_send(
            conn,
            error("UNAUTHORIZED", "send hello first")
        )
        return

    for field in ("id", "from", "to", "body"):
        if not isinstance(env.get(field), str) or not env[field]:
            await safe_send(
                conn,
                error("BAD_FORMAT", f"missing field {field}")
            )
            return

    if env["from"] != conn.user_id:
        await safe_send(
            conn,
            error("UNAUTHORIZED", "from does not match hello")
        )
        return

    if len(env["body"]) > MAX_BODY:
        await safe_send(conn, error("TOO_LARGE"))
        return

    # Store before acknowledging.
    stored, is_new = store.save_message(env)

    # Acknowledge sender.
    await safe_send(conn, {
        "v": 1,
        "type": "ack",
        "id": stored["id"],
        "seq": stored["seq"]
    })

    # Duplicate messages are acknowledged but not delivered again.
    if not is_new:
        return

    # Deliver to sender's other devices and recipient devices.
    targets = set(resolve(stored["to"])) | {
        stored["from"]
    }

    for user in targets:
        for connection in manager.conns_for(user):
            if connection is not conn:
                await safe_send(connection, stored)
