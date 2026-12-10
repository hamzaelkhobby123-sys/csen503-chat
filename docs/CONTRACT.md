# CONTRACT v1.1 (A, B, C, D must agree; update this file when anything changes)

## Decisions
- Stack: Python 3 + FastAPI/asyncio, SQLite, vanilla JS client.
- Server: laptop, listens on 0.0.0.0:8000. Network: laptop mobile hotspot (usually 192.168.137.1).
- Protocol 1: WebSocket at /ws, custom compact text format CMP (see docs/PROTOCOL.md). JSON over WebSocket stays at /ws/json for testing.
- Protocol 2: HTTP REST + Server-Sent Events (SSE).
- Seq: global, increasing, assigned by the server only.
- Delivery: at-least-once + dedup by id = effectively exactly-once.

## Envelope (canonical form used by every role; Protocol 2 sends it as JSON, Protocol 1 encodes the same fields as CMP frames)
{"v":1,"type":"msg","id":"<uuid>","from":"alice","to":"bob | group:12",
 "seq":null,"ts":1731500000,"body":"hello"}
- id: client-generated UUID. Retries reuse the SAME id.
- seq: server fills it in. Clients send null.
- ts: client send time (epoch seconds).
- body: max 4000 characters.

## Types
- hello: {"v":1,"type":"hello","from":"alice","token":"<optional until D's login exists>","last_seq":42}
  First frame after every (re)connect.
- msg:   as above.
- ack:   {"v":1,"type":"ack","id":"<uuid>","seq":43}   server -> sender
- sync:  {"v":1,"type":"sync","up_to":57}              server -> client, replay finished
- ping / pong: {"v":1,"type":"ping"}                   server pings every 15s, closes after 30s silence
- error: {"v":1,"type":"error","code":"BAD_FORMAT","detail":"..."}
- Error codes: BAD_FORMAT, UNKNOWN_TYPE, TOO_LARGE, UNAUTHORIZED

## Delivery rules
1. Server stores BEFORE acking.
2. Client keeps unacked messages and resends with the SAME id every 2-3 s until acked.
3. Server ignores repeated ids: re-acks with the same seq, no re-store, no re-delivery.
4. Client dedups incoming messages by id and sorts by seq.
5. On reconnect client sends hello with last_seq; server replays every message
   involving that user with seq > last_seq, then sends sync.
6. A message to an offline user is still stored; replay delivers it later.

## Core interface (A <-> B)   server/core/router.py
async handle_incoming(envelope: dict, conn)
conn.send(envelope)   # async
conn.user_id, conn.close()
B's adapter wraps a transport in a conn object, calls handle_incoming for every
frame, and calls manager.remove(conn) in a finally block.

## Storage interface (A <-> D)   server/storage/
A store is a class with a no-argument constructor and four methods:
- save_message(env) -> (stored_env, is_new)   # repeated id -> original message, is_new=False
- get_messages_since(user, seq) -> list[env]  # sent, received or via user's groups, ordered by seq
- resolve_recipients(to) -> list[user_id]     # "bob" -> ["bob"]; "group:12" -> its members
- last_seq() -> int                           # highest seq assigned so far
DB: messages.id UNIQUE. Acceptance test: python bench/test_store_contract.py <module>:<Class>

## Protocol 2 endpoints (B)
- POST /send              body = msg envelope, returns the ack envelope
- GET  /events?user=bob   SSE stream. Replays missed messages, then streams live.
                          SSE event id = seq; the browser's Last-Event-ID header is last_seq.
- GET  /sync?user=bob&since=42   JSON list of missed messages

## Accounts, groups, metrics (D)   server/storage/, server/metrics/
Auth: send the login token as `Authorization: Bearer <token>` (or `?token=` where
headers are awkward, e.g. EventSource). Missing/invalid token -> 401. Tokens last 7 days.
Usernames: 1-32 chars, letters, digits, _ . -  (no ':' so a user can never look like "group:12").

- POST /register   {"username","password"} -> 201 {"username"} | 400 invalid | 409 taken
- POST /login      {"username","password"} -> {"token","username"} | 401
- POST /logout     (token) -> 204
- GET  /me         -> {"username","groups":[group...]}
- GET  /users      -> ["alice","bob",...]          (conversation list, with /groups)
- GET  /history?with=bob&since=0&limit=200     (or with=group:12; omit `with` = all my messages)
                   -> list of msg envelopes, oldest first, seq > since. Group: members only.
- GET  /groups     -> my groups
- POST /groups     {"name","members":["bob","carol"]} -> 201 group (creator is owner + member)
- GET  /groups/{id}                   -> group (members only, else 404)
- POST /groups/{id}/members  {"username"} -> group      (any member can add)
- DELETE /groups/{id}/members/{user}  -> group | {"left": id}   (owner removes anyone; others only leave)
- group object: {"id":12,"to":"group:12","name","owner","members":[...],"created_at"}
- GET  /metrics    -> {"uptime_s","connections","msgs_per_sec","messages_total","per_protocol":
                       {"ws-json"|"ws-cmp"|"http-sse"|"rest": {"frames_in","frames_out","bytes_in","bytes_out"}},
                       "totals","errors":{code:count},"errors_total","http_requests","store":{"messages","users","groups"}}
- GET  /metrics/live  auto-refreshing dashboard for the demo.
  Metrics are counted by an ASGI middleware (protocol chosen by URL path), so adapters need no hooks.

## Integration hooks for A (Phase 2 step 2)
- router.py: `from ..storage.db import store` instead of `store = MemoryStore()` (one shared instance;
  the HTTP API uses the same object, so groups created over HTTP drive the router's fan-out).
- on_hello: `if store.user_for_token(env.get("token")) != user: error UNAUTHORIZED` (once C sends tokens).
- on_msg: `if not store.can_send(conn.user_id, env["to"]): error UNAUTHORIZED` (only members post to a group).
- DB file: $CHAT_DB, default chat.db in the repo root (git-ignored). Delete it to reset.
