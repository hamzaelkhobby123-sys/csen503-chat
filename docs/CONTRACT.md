# CONTRACT v1.1 (A, B, C, D must agree; update this file when anything changes)

## Decisions
- Stack: Python 3 + FastAPI/asyncio, SQLite, vanilla JS client.
- Server: laptop, binds to 0.0.0.0; development port is configurable (8000 for benchmarks or 8081 for the browser demo). Network: same Wi-Fi/hotspot; use the server LAN IP from other devices.
- Implemented transport in this repository: WebSocket at /ws/json, JSON envelopes.
- Planned (not implemented in this repository snapshot): HTTP REST + Server-Sent Events (SSE).
- Seq: global, increasing, assigned by the server only.
- Delivery: at-least-once + dedup by id = effectively exactly-once.

## Envelope (JSON, used by every role and both protocols)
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
2. Browser client keeps unacked messages and retries with the SAME id every 2.5 s until acked.
3. Server ignores repeated ids: re-acks with the same seq, no re-store, no re-delivery.
4. Browser client deduplicates incoming messages by id and sorts by seq.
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

## Accounts, groups, metrics (D)
- POST /register   {"username","password"} -> 201
- POST /login      {"username","password"} -> {"token": "..."}
- GET  /history?with=bob&since=0   (or

## Snapshot implementation note
The current checked-in snapshot includes only the WebSocket adapter and an
in-memory store. REST/SSE, SQLite persistence, authentication, and group
membership described elsewhere in this contract are planned interfaces or
other-member deliverables and are not verified as present here. `MemoryStore`
does not survive server restart.


## Persistence implementation
SQLite persistence is implemented as an opt-in backend (`CHAT_STORE=sqlite`,
`CHAT_DB_PATH` optional). Memory remains the default. REST/SSE, auth, and group
membership are not implemented in this client/server snapshot.

## HTTP API completion note (Person C integration)
The FastAPI app now mounts `server/http_api.py` and exposes `/send`, `/sync`, `/events` (SSE), `/history`, `/register`, `/login`, `/groups`, `/groups/{id}/members`, and `/metrics`. REST sends share the configured store and return the same ACK envelope; SSE replays from `Last-Event-ID` and polls for subsequent messages. Group recipient expansion is wired into WebSocket and HTTP message delivery.

**Prototype/security limits:** user credentials, bearer tokens, and group membership are currently process-local registries; they are lost on restart and are not backed by SQLite. `/send`, `/sync`, `/history`, and `/events?user=...` currently accept caller-supplied identities without enforcing bearer authorization. This is suitable only for local coursework/demo, not deployment on an untrusted network. Group membership mutation currently requires a valid process-local bearer token but does not yet enforce owner/admin roles. SQLite message persistence remains opt-in (`CHAT_STORE=sqlite`).
