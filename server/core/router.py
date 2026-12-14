"""Message router: validate -> store -> ack -> deliver. Replay on hello."""
import logging
import os
import re

from .conn_manager import ConnectionManager
from ..storage.db import store      # D's SqliteStore: the ONE shared instance (the HTTP API uses it too)

log = logging.getLogger("router")

manager = ConnectionManager()

MAX_BODY = 4000
# Set REQUIRE_AUTH=1 for the demo: hello must carry a valid login token.
REQUIRE_AUTH = os.getenv("REQUIRE_AUTH", "0") == "1"
# Set LOG_MESSAGES=1 to print every stored message body (start_demo.ps1 does).
# It shows exactly what the server holds: plaintext for normal chats,
# "enc1:..." ciphertext for end-to-end encrypted chats. Off by default so
# load tests are not slowed down by console output.
LOG_MESSAGES = os.getenv("LOG_MESSAGES", "0") == "1"
LOG_BODY_CHARS = 80
ENCRYPTED_BODY = re.compile(r"enc\d+:")     # client/e2e.js prefix; the server cannot read these

# Adapter class name -> protocol name shown in the message log.
PROTOCOL_NAMES = {"Conn": "ws-json", "CmpConn": "ws-cmp", "RequestConn": "http",
                  "SseConn": "http", "TcpConn": "tcp-cmd"}


def log_message(stored, conn):
    """One line per new message, e.g.  MSG #12 alice -> bob [ws-json] 54 chars: enc1:Xy..."""
    body = stored["body"]
    shown = body if len(body) <= LOG_BODY_CHARS else body[:LOG_BODY_CHARS] + "..."
    proto = PROTOCOL_NAMES.get(type(conn).__name__, type(conn).__name__)
    tag = "ENCRYPTED" if ENCRYPTED_BODY.match(body) else "plain"
    log.info("MSG #%s %s -> %s [%s] %s, %d chars: %r",
             stored["seq"], stored["from"], stored["to"], proto, tag, len(body), shown)


def error(code, detail=""):
    return {"v": 1, "type": "error", "code": code, "detail": detail}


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
        pass
    else:
        await safe_send(conn, error("UNKNOWN_TYPE", t))


async def on_hello(env, conn):
    """Register the user and replay everything newer than their last_seq."""
    user = env.get("from")
    if not isinstance(user, str) or not user:
        await safe_send(conn, error("BAD_FORMAT", "hello needs 'from'"))
        return

    if REQUIRE_AUTH and store.user_for_token(env.get("token")) != user:
        await safe_send(conn, error("UNAUTHORIZED", "invalid or missing token"))
        return

    checkpoint = env.get("last_seq", 0)
    if isinstance(checkpoint, bool) or not isinstance(checkpoint, int) or checkpoint < 0:
        await safe_send(conn, error("BAD_FORMAT", "hello last_seq must be a non-negative integer"))
        return
    if checkpoint > store.last_seq():
        checkpoint = 0      # stale cursor (e.g. database was reset): replay everything, clients dedup by id

    conn.user_id = user
    manager.add(user, conn)

    for message in store.get_messages_since(user, checkpoint):    # replay
        await safe_send(conn, message)
    await safe_send(conn, {"v": 1, "type": "sync", "up_to": store.last_seq()})


async def on_msg(env, conn):
    """Validate, store, acknowledge, and deliver a message."""
    if conn.user_id is None:
        await safe_send(conn, error("UNAUTHORIZED", "send hello first"))
        return

    for field in ("id", "from", "to", "body"):
        if not isinstance(env.get(field), str) or not env[field]:
            await safe_send(conn, error("BAD_FORMAT", f"missing field {field}"))
            return

    if env["from"] != conn.user_id:
        await safe_send(conn, error("UNAUTHORIZED", "from does not match hello"))
        return

    if len(env["body"]) > MAX_BODY:
        await safe_send(conn, error("TOO_LARGE"))
        return

    if not store.can_send(env["from"], env["to"]):          # only group members post to a group
        await safe_send(conn, error("UNAUTHORIZED", "not allowed to message this recipient"))
        return

    stored, is_new = store.save_message(env)                # 1. store FIRST
    await safe_send(conn, {"v": 1, "type": "ack",           # 2. then ack
                           "id": stored["id"], "seq": stored["seq"]})
    if not is_new:
        return                                              # 3. duplicate: re-ack only
    if LOG_MESSAGES:
        log_message(stored, conn)

    targets = set(store.resolve_recipients(stored["to"])) | {stored["from"]}
    for user in targets:                                    # 4. deliver to online devices
        for c in manager.conns_for(user):
            if c is not conn:
                await safe_send(c, stored)