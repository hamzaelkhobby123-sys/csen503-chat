## Server core, transport layer and reliability (Member A)

**Architecture**
- One laptop runs a Python FastAPI/asyncio server; phones connect over TCP (WebSocket) on the laptop's Wi-Fi hotspot, server bound to 0.0.0.0:8082. The same port also serves the web client.
- A single event loop handles all clients concurrently. A connection manager maps each user_id to its live connections (a set, so one user can have several devices).
- The core is transport-independent: protocol adapters decode frames into one envelope dict and call `handle_incoming(env, conn)`. The core only needs `conn.send()`, `conn.close()`, `conn.user_id`.

**Message path (validate, store, ack, deliver)**
- Each message carries a client-generated UUID. The server validates fields, stores the message and assigns a global increasing `seq`, then acks the sender, then pushes it to the recipient's online devices.
- The message is stored before the ack, so an acked message can never be lost by a server crash.

**Reliability: no loss, no duplication**
- Client retries an unacked message with the SAME id. The server re-acks with the original seq and does not store or deliver it again (duplicate ignored).
- Delivery is at-least-once; dedup by id on server and client makes it effectively exactly-once.
- Offline sync: on reconnect the client sends `hello` with its `last_seq`; the server replays every message involving that user with a higher seq, then sends `sync`. No manual refresh is needed.
- A message for an offline user is stored anyway, so replay delivers it later.

**Failure handling**
- A stale or unknown `last_seq` (for example after a server restart) makes the server replay everything; clients dedup by id, so a server restart cannot hide messages from a client.
- A socket that connects but never sends `hello` is closed after 10 s.
- All socket I/O is wrapped in try/except; the registry is cleaned in a `finally` block, so a closed or crashed client never affects others.
- Heartbeat: the server pings every 15 s and closes connections silent for 30 s, which detects phones that lost Wi-Fi without closing the socket.
- Sends have a 5 s timeout so one slow client cannot stall delivery to the others.
- Malformed input gets an error frame (BAD_FORMAT, UNKNOWN_TYPE, TOO_LARGE, UNAUTHORIZED) and never crashes the connection.

**Performance: latency and scalability** (localhost, JSON over WebSocket, in-memory store, 50 msgs/client at 10 ms intervals)

| Clients | Avg latency | p95 latency | Throughput | Loss / dups |
|---|---|---|---|---|
| 2 | 0.65 ms | 0.94 ms | 130 msg/s | 0 / 0 |
| 10 | 0.85 ms | 1.12 ms | 654 msg/s | 0 / 0 |
| 50 | 3.39 ms | 5.37 ms | 3,221 msg/s | 0 / 0 |
| 100 | 8.75 ms | 36.21 ms | 7,746 msg/s | 0 / 0 |

- Latency stays under 1 ms up to 10 clients and grows with load; the p95 jump at 100 clients (36 ms vs 8.75 ms average) shows messages queueing in the single event loop.
- Stress test (no send delay): throughput plateaus at roughly 11,000-14,000 msg/s (peak 13,890 msg/s at 200 clients), and average latency grows with client count (52.6 ms at 100, 93.6 ms at 200, 207 ms at 500) as messages queue in the single event loop. The server slows down under overload but never lost or duplicated a message at 500 simultaneous clients. These are lower bounds: the load generator shares the laptop with the server.
- Limits of the test: best-case numbers, since the load generator shares the laptop with the server and no Wi-Fi hop is involved. Throughput rises with offered load and is not the server's maximum.
- Zero loss and zero duplicates in over 100,000 test messages across all runs (in-memory store and D's SQLite store); acks equal messages sent.
- With D's SQLite store: up to 10 clients the store adds at most about 1 ms; with the database on disk, throughput saturates at roughly 4,500-5,500 msg/s versus about 11,000 msg/s for SQLite in RAM (and about 13,900 msg/s for the earlier dict store), because each message is written to disk before it is acked and writes queue in the single event loop. At 500 clients on disk the average latency is 816 ms, still with zero loss or duplicates. Single runs, loopback, load generator on the same laptop.
- The store alone, measured on the demo laptop (10,000 messages): about 52 us per save on disk (WAL), about 6 us for SQLite in RAM, so the disk store alone allows about 8,500 saves/s, consistent with the full-server disk ceiling above.

**Verified by automated tests** (`python bench/run_all.py tests`, 10 tests)
- Delivery plus ack, duplicate ignored, offline replay in order, abrupt client death leaves others unaffected, malformed or oversized input answered with an error code while the connection survives, a silent client dropped by the heartbeat after about 45 s, and a connection that never sends `hello` closed after 10 s.
