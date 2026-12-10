"""Protocol 2 adapter: JSON over HTTP + Server-Sent Events (SSE).

    POST /send                    send a message, the response body is the ack
    GET  /events?user=bob         SSE stream: replay missed messages, then live push
    GET  /sync?user=bob&since=42  one-shot catch-up (JSON list)

Like the WebSocket adapters, everything goes through the core's
handle_incoming(), so validation, dedup, seq numbers, storage and delivery are
the same for every protocol. Only the wire format differs.

How the pieces plug into the core (which only knows "a conn with send()"):
  * POST /send  -> RequestConn: collects the core's single reply (ack or error)
                   and returns it as the HTTP response. It is NOT registered in
                   the connection manager, so nothing is pushed to it.
  * GET /events -> SseConn: registered in the manager like a WebSocket. Its
                   send() puts the envelope in a queue, and the SSE response
                   streams the queue. Real push, no polling.
Auth: "Authorization: Bearer <token>" or ?token=<token> (browsers cannot set
headers on EventSource). Only enforced when REQUIRE_AUTH=1, as in the core.
"""
import asyncio
import json
import logging
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..core.conn_manager import Conn
from ..core.router import REQUIRE_AUTH, error, handle_incoming, manager, store
from .codec_cmp import ID_RE, MAX_BODY, TO_RE, USER_RE, ProtocolError

log = logging.getLogger("http_sse")
router = APIRouter()

MAX_REQUEST_BYTES = 16384     # reject huge POST bodies early
KEEPALIVE_SECONDS = 15        # SSE comment line when idle, keeps proxies/phones from closing
QUEUE_SIZE = 1000             # a client this far behind is dropped; it can reconnect and replay

# core error code -> HTTP status
STATUS = {"BAD_FORMAT": 400, "UNKNOWN_TYPE": 400, "TOO_LARGE": 413, "UNAUTHORIZED": 401}


# ---------------------------------------------------------------- helpers
def _error_response(code: str, detail: str = "") -> JSONResponse:
    return JSONResponse(error(code, detail), status_code=STATUS.get(code, 400))


def _token(request: Request):
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.query_params.get("token")


def _validate_msg(data) -> dict:
    """JSON body of POST /send -> canonical msg envelope (syntax checks only)."""
    if not isinstance(data, dict):
        raise ProtocolError("BAD_FORMAT", "body must be a JSON object")
    if data.get("type", "msg") != "msg":
        raise ProtocolError("BAD_FORMAT", "POST /send only accepts type 'msg'")
    if data.get("v", 1) != 1:
        raise ProtocolError("BAD_FORMAT", "unsupported version")
    mid, frm, to, body = (data.get(k) for k in ("id", "from", "to", "body"))
    if not isinstance(mid, str) or not ID_RE.match(mid):
        raise ProtocolError("BAD_FORMAT", "invalid id")
    if not isinstance(frm, str) or not USER_RE.match(frm):
        raise ProtocolError("BAD_FORMAT", "invalid sender")
    if not isinstance(to, str) or not TO_RE.match(to):
        raise ProtocolError("BAD_FORMAT", "invalid recipient")
    if not isinstance(body, str) or not body:
        raise ProtocolError("BAD_FORMAT", "missing field body")
    if len(body) > MAX_BODY:
        raise ProtocolError("TOO_LARGE", "body too large")
    ts = data.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, int) or ts < 0:
        ts = int(time.time())
    return {"v": 1, "type": "msg", "id": mid, "from": frm, "to": to,
            "seq": None, "ts": ts, "body": body}


def _sse_event(env: dict) -> str:
    """Envelope -> one SSE event. `id` = seq, so Last-Event-ID is the client's last_seq."""
    lines = []
    if env.get("type") == "msg" and env.get("seq"):
        lines.append(f"id: {env['seq']}")
    lines.append(f"event: {env.get('type', 'message')}")
    lines.append("data: " + json.dumps(env, separators=(",", ":")))   # one line, JSON escapes newlines
    return "\n".join(lines) + "\n\n"


# ---------------------------------------------------------------- conns for the core
class RequestConn(Conn):
    """Stands in for the sender during one POST /send."""

    def __init__(self, user):
        super().__init__(None)
        self.user_id = user
        self.replies = []

    async def send(self, env):
        self.replies.append(env)

    async def close(self):
        pass


class SseConn(Conn):
    """A long-lived SSE client. The core calls send(); the stream reads the queue."""

    def __init__(self):
        super().__init__(None)
        self.queue = asyncio.Queue(maxsize=QUEUE_SIZE)

    async def send(self, env):
        self.queue.put_nowait(env)         # QueueFull -> core's safe_send drops this client

    async def close(self):
        try:
            self.queue.put_nowait(None)    # sentinel: end the stream
        except asyncio.QueueFull:
            pass


# ---------------------------------------------------------------- endpoints
@router.post("/send")
async def send(request: Request):
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_REQUEST_BYTES:
        return _error_response("TOO_LARGE", "request too large")
    raw = await request.body()
    if len(raw) > MAX_REQUEST_BYTES:
        return _error_response("TOO_LARGE", "request too large")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return _error_response("BAD_FORMAT", "invalid JSON")
    try:
        env = _validate_msg(data)
    except ProtocolError as e:
        return _error_response(e.code, e.detail)

    # The core checks tokens only in hello, so POST /send checks its own.
    if REQUIRE_AUTH and store.user_for_token(_token(request)) != env["from"]:
        return _error_response("UNAUTHORIZED", "invalid or missing token")

    conn = RequestConn(env["from"])
    await handle_incoming(env, conn)                 # validate -> store -> ack -> deliver
    reply = conn.replies[0] if conn.replies else error("BAD_FORMAT", "no reply from core")
    if reply.get("type") == "error":
        return _error_response(reply["code"], reply.get("detail", ""))
    return JSONResponse(reply)                       # the ack


@router.get("/events")
async def events(request: Request, user: str = "", since: int = 0):
    if not USER_RE.match(user):
        return _error_response("BAD_FORMAT", "invalid user")
    cursor = since
    try:                                            # browsers send Last-Event-ID on auto-reconnect
        cursor = int(request.headers.get("last-event-id", since))
    except ValueError:
        pass
    cursor = max(0, cursor)

    conn = SseConn()
    hello = {"v": 1, "type": "hello", "from": user, "last_seq": cursor, "token": _token(request)}
    await handle_incoming(hello, conn)               # registers conn, replays, queues sync
    if conn.user_id is None:                         # rejected (bad token...): reply with the error
        first = conn.queue.get_nowait() if not conn.queue.empty() else error("UNAUTHORIZED")
        return _error_response(first.get("code", "UNAUTHORIZED"), first.get("detail", ""))

    async def stream():
        try:
            yield "retry: 2000\n\n"                  # browser reconnect delay (ms)
            while True:
                try:
                    env = await asyncio.wait_for(conn.queue.get(), KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    conn.last_seen = time.time()
                    yield ": keep-alive\n\n"
                    continue
                if env is None:                      # the core closed us (idle timeout)
                    break
                conn.last_seen = time.time()         # a write that works means the client is alive
                yield _sse_event(env)
        finally:
            manager.remove(conn)                     # ALWAYS clean the registry

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/sync")
def sync(request: Request, user: str = "", since: int = 0):
    if not USER_RE.match(user) or since < 0:
        return _error_response("BAD_FORMAT", "need a valid user and since >= 0")
    if REQUIRE_AUTH and store.user_for_token(_token(request)) != user:
        return _error_response("UNAUTHORIZED", "invalid or missing token")
    return store.get_messages_since(user, since)
