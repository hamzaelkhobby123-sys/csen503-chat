# Protocol Specification

Owner: Member B. The canonical envelope and delivery rules are in `CONTRACT.md`.
This file defines the two **wire formats** that carry that envelope.

## 1. Architecture

```
 Phone --CMP text frames over WebSocket (/ws)--> ws_cmp adapter --+
                                                                   +--> canonical envelope --> core --> storage
 Phone --JSON over HTTP + SSE (/send, /events)--> http adapter ----+
 (test) JSON over WebSocket (/ws/json) -----------------------------+
```

- Each adapter decodes its wire format into the **canonical envelope** (a Python dict) and calls `handle_incoming(env, conn)`.
- The core sends replies with `conn.send(env)`. The adapter's `Conn` subclass encodes them for its own wire format.
- The core never sees a wire format. Adding a protocol means adding an adapter, not changing the core.

## 2. Why the two protocols are different protocols

| | Protocol 1: CMP over WebSocket | Protocol 2: JSON over HTTP + SSE |
|---|---|---|
| Transport | One persistent WebSocket | HTTP request/response + one-way SSE stream |
| Syntax | Custom positional, pipe-delimited text | JSON objects with named keys |
| Interaction | Full duplex on one connection | POST to send, SSE to receive (two channels) |
| Reconnect | Client code sends `HELLO` with `last_seq` | Browser `EventSource` reconnects, sends `Last-Event-ID` |
| Overhead | Lowest (no key names, no HTTP headers per message) | Higher (JSON keys + HTTP headers) |
| Debugging | Needs a WebSocket tool | `curl` / browser |

## 3. Canonical envelope (from CONTRACT)

`{"v":1,"type":"msg","id":"<uuid>","from":"alice","to":"bob | group:12","seq":null,"ts":1731500000,"body":"hello"}`

| Type | Direction | Fields |
|---|---|---|
| `hello` | C to S | `from`, `last_seq`, optional `token` (first frame after every connect) |
| `msg` | both | `id`, `from`, `to`, `seq`, `ts`, `body` (max 4000 chars) |
| `ack` | S to C | `id`, `seq` |
| `sync` | S to C | `up_to` (replay finished) |
| `ping` / `pong` | both | none |
| `error` | S to C | `code`, `detail` |

Error codes: `BAD_FORMAT`, `UNKNOWN_TYPE`, `TOO_LARGE`, `UNAUTHORIZED`.

## 4. Protocol 1: CMP (Compact Message Protocol)

**Rules**
- One message per WebSocket **text** frame, UTF-8. Binary frames are rejected with `BAD_FORMAT`.
- Fields are separated by `|`. The **last field is free text** (`body` or `detail`) and may contain `|` and newlines.
- Every field before it is validated and never contains `|`:
  - user name: `[A-Za-z0-9_.-]{1,32}` (same rule as the accounts in `storage/sqlite_store.py`)
  - recipient: user name or `group:<digits>`
  - id: `[A-Za-z0-9-]{8,64}`
  - numbers: non-negative integers
- Verbs are uppercase. A frame longer than 5000 characters is rejected with `TOO_LARGE`.
- Clients send `seq` as `0`. The server fills it in.
- `HELLO` has 4 or 5 fields. The optional 5th field is the login token from `/login`. It is URL-safe, so it never contains `|`. The core validates it (required when `REQUIRE_AUTH=1`).
- A connection that does not send `HELLO` within **10 seconds** is closed by the server.

| Direction | Frame |
|---|---|
| C to S | `HELLO\|1\|<user>\|<last_seq>[\|<token>]` (token optional, may be empty) |
| both | `MSG\|<id>\|<from>\|<to>\|<seq>\|<ts>\|<body>` |
| S to C | `ACK\|<id>\|<seq>` |
| S to C | `SYNC\|<up_to>` |
| S to C | `ERR\|<code>\|<detail>` |
| both | `PING` / `PONG` |

**Example**

```
C>S  HELLO|1|alice|0
S>C  SYNC|0
C>S  MSG|3f2b9c1e-aaaa-bbbb-cccc-1234567890ab|alice|bob|0|1731500000|hi | there
S>C  ACK|3f2b9c1e-aaaa-bbbb-cccc-1234567890ab|1
```

**Errors**: a malformed frame gets `ERR|BAD_FORMAT|...` and the connection stays open.

## 5. Protocol 2: JSON over HTTP + SSE

| Endpoint | Purpose |
|---|---|
| `POST /send` | Body = JSON `msg` envelope. Returns the `ack` envelope (or an `error` envelope) |
| `GET /events?user=bob` | SSE stream: replays missed messages, then streams live. SSE `id` = `seq`; the browser's `Last-Event-ID` header = `last_seq` |
| `GET /sync?user=bob&since=42` | JSON list of missed messages |

## 6. Sequence flows

### Send

```mermaid
sequenceDiagram
    participant A as Alice
    participant S as Server
    participant B as Bob
    A->>S: msg(id=X, to=bob)
    S->>S: validate, store, seq=17
    S-->>A: ack(id=X, seq=17)
    S->>B: msg(id=X, seq=17)
```

### Retry (no duplication)

```mermaid
sequenceDiagram
    participant A as Alice
    participant S as Server
    A->>S: msg(id=X)
    Note over A,S: ack lost
    A->>S: msg(id=X) same id
    S->>S: id already stored, skip
    S-->>A: ack(id=X, seq=17)
```

### Reconnect and sync

```mermaid
sequenceDiagram
    participant B as Bob
    participant S as Server
    B->>S: hello(from=bob, last_seq=N)
    S->>B: msg(seq=N+1) ... msg(seq=M)
    S->>B: sync(up_to=M)
```

## 7. Testing

- `python bench/test_codec_cmp.py`: codec unit tests (round trips, token, usernames, malformed input).
- `python bench/test_cmp_live.py`: end-to-end test against a running server (delivery, dedup, errors, replay, hello timeout).
