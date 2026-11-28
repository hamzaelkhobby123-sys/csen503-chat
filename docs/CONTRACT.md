# CONTRACT (v1): agreed by A, B, C, D

## Stack
Python 3 + FastAPI/asyncio, SQLite, vanilla JS client. Server: 0.0.0.0:8000.

## Message envelope (JSON, all roles use this)
{"v":1,"type":"msg","id":"<uuid>","from":"alice","to":"bob | group:12",
 "seq":null,"ts":1731500000,"body":"hello"}

- `id`: client-generated UUID, used for dedup. Retries reuse the SAME id.
- `seq`: assigned by the server only, global, increasing.
- `ts`: client send time (epoch seconds).

## Types
- hello: {"v":1,"type":"hello","from":"alice","last_seq":42}   (first frame after every (re)connect)
- msg:   see above
- ack:   {"v":1,"type":"ack","id":"<uuid>","seq":43}           (server -> sender)
- sync:  {"v":1,"type":"sync","up_to":57}                      (server -> client, replay finished)
- ping / pong: {"v":1,"type":"ping"}
- error: {"v":1,"type":"error","code":"BAD_FORMAT","detail":"..."}

## Delivery rules
- Server stores BEFORE acking.
- Client resends unacked messages with the same id until acked.
- Server ignores repeated ids (re-acks with the same seq, no re-delivery).
- Client dedups incoming messages by id and sorts by seq.
- On reconnect the server replays all messages with seq > last_seq.

## Core interface (A <-> B)
async handle_incoming(envelope: dict, conn)
conn.send(envelope)  # async
conn.user_id, conn.close()

## Storage interface (A <-> D)
save_message(env) -> (stored_env, is_new)
get_messages_since(user, seq) -> list[env]
resolve_recipients(to) -> list[user_id]   # "bob" -> ["bob"], "group:12" -> members

## REST endpoints (B, C, D)
POST /register, POST /login, GET /history?with=, GET /groups, GET /metrics

## Error codes
BAD_FORMAT, UNKNOWN_TYPE, TOO_LARGE, UNAUTHORIZED

## Git rules
Branch per feature, pull requests, commit under your OWN name.
If anyone changes the envelope, update this file and tell the team the same day.