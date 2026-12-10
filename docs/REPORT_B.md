# Member B: Application-layer protocols

Code: `server/protocols/` (`codec_cmp.py`, `ws_cmp.py`, `http_sse.py`, `codec_tcp.py`, `tcp_cmd.py`).
Full wire specs, examples and sequence diagrams: `docs/PROTOCOL.md`.

## Design decisions

- **One canonical envelope, three wire formats.** Every adapter decodes its format into the same dict and calls `handle_incoming(env, conn)`. The core never sees a wire format, so dedup, seq numbers, storage, replay and delivery are identical for every protocol.
- **Protocols differ in syntax, framing and interaction**, not only in transport. This is what makes them separate application-layer protocols and not one format on several transports (table below).
- **Adapters reuse the core's `Conn` interface.** A protocol only has to implement `send(env)`: a WebSocket text frame (CMP), a queue drained by an SSE response (HTTP+SSE), or bytes on a TCP socket (TCP-CMD). A registered connection is always removed in a `finally` block.
- **Replay on reconnect comes from the core.** CMP sends `HELLO ... last_seq`, SSE sends `Last-Event-ID` (= `seq`), TCP-CMD sends `LOGIN ... last_seq`. All three become the same `hello` envelope.
- **SSE is real push**, not polling: the core delivers into a per-client queue and the stream writes it immediately.

## The three protocols

| | 1. CMP over WebSocket | 2. JSON over HTTP + SSE | 3. TCP-CMD over raw TCP |
|---|---|---|---|
| Transport | One persistent WebSocket | HTTP POST up, SSE stream down | Plain TCP socket, port 9000 |
| Syntax | Positional text, `\|`-separated | JSON, named keys | Command lines, numeric replies, `*` pushes |
| Body | Last field, free text | JSON string (escaped) | Length-prefixed raw bytes |
| Sender | Explicit `from` | Explicit `from` | Implied by `LOGIN` |
| Reconnect | `HELLO last_seq` | `Last-Event-ID` | `LOGIN last_seq` |
| Runs on phones | Yes | Yes | No (browsers cannot open raw TCP), laptop client |

- **CMP**: `MSG|id|from|to|seq|ts|body`, `ACK|id|seq`, `SYNC|up_to`, `ERR|code|detail`. Smallest frames among the phone-capable protocols.
- **HTTP+SSE**: `POST /send` returns the ack, `GET /events` streams one JSON envelope per event (`id:` = `seq`), `GET /sync` returns a JSON array. Easy to debug with `curl`.
- **TCP-CMD**: `LOGIN`, `SEND <id> <to> <len>` + body, replies like `200 ACK <id> <seq>`. Own framing, no escaping needed.

## Encapsulation and error handling

- Every decoder validates before the core sees anything: field count, user name (`[A-Za-z0-9_.-]{1,32}`), recipient (user or `group:<n>`), id format, integers, body size (4000 chars).
- A malformed message never crashes a connection. CMP and TCP-CMD answer with an error frame, HTTP answers with an `error` envelope and a status (400, 401, 413).
- Header fields can never contain the separator, so frames cannot be confused. Encoders refuse such values, and bodies never need escaping.
- Unauthenticated connections are closed after 10 s. Idle SSE and TCP clients are kept alive by heartbeats. Slow clients are dropped by a send timeout or a full queue and replay on reconnect.

## Performance comparison

<!-- BENCH:START -->
| Protocol | ack RTT median (ms) | ack RTT p95 | delivery median (ms) | delivery p95 | bytes up | bytes ack | bytes push | bytes total / message |
|---|---|---|---|---|---|---|---|---|
| CMP / WebSocket | 0.21 | 0.33 | 0.25 | 0.38 | 112 | 46 | 110 | 268 |
| JSON / HTTP + SSE | 0.54 | 0.74 | 0.52 | 0.71 | 258 | 199 | 203 | 660 |
| TCP-CMD / raw TCP | 0.14 | 0.24 | 0.18 | 0.27 | 84 | 50 | 116 | 250 |

*300 messages per protocol after 30 warm-up, body 20 bytes, server localhost, measured 2026-12-10 15:46. Bytes = application layer + WebSocket frame headers; HTTP uses a minimal 4-header client, browsers send more.*

<!-- BENCH:END -->

- **Bytes are deterministic.** HTTP+SSE costs a fixed header overhead per message (about 390 bytes in our runs, the same for a 20 B and a 400 B body), which is about 2.5 times the size of CMP for short chat messages and about 1.4 times for 400 B bodies. CMP and TCP-CMD are within about 20 bytes of each other; the difference is the WebSocket frame header.
- **Latency on localhost is below 1 ms for all three, and the differences are within run-to-run noise** (repeated runs swapped the order of CMP and HTTP+SSE). Localhost measures software cost only, so it cannot separate the protocols.
- **Wi-Fi run (second device, near vs far from the access point):** fill in after running the benchmark with `--host <laptop IP>` from another laptop.

## Testing

- Unit tests: `bench/test_codec_cmp.py`, `bench/test_tcp_codec.py`.
- End-to-end tests against a running server: `bench/test_cmp_live.py`, `bench/test_http_live.py`, `bench/test_tcp_live.py`. They cover delivery, ack, duplicate ids, malformed input, offline replay, login timeout and cross-protocol delivery (a message sent over one protocol arrives on another).

## Limitations

- TCP-CMD cannot be used from phone browsers, so the phones demo CMP and HTTP+SSE and TCP-CMD is demonstrated from a laptop terminal.
- The benchmark runs messages one at a time. It measures per-message latency, not throughput under load (see the scalability results of Member A's load test).
