# Defense preparation: Member A (server core and reliability)

Answer in your own words. Each answer below is the short version; know the reason behind it.
Numbers come from docs/RESULTS.md. Run the project once before the defense so you have seen it work.

## The core questions
1. **What does the server guarantee?** Every message accepted is stored before it is acked, gets a
   server-assigned increasing `seq`, and is never delivered twice to the same client. A client that
   was offline gets everything newer than its `last_seq` when it reconnects.
2. **Why store before ack?** If the server crashed between ack and store, the sender would believe the
   message was safe when it was lost. Storing first means an ack always means "durable".
3. **How are duplicates handled?** The client UUID is the message id. A resend of the same id is
   recognised by the store (`save_message` returns `is_new = False`); the server acks it again with the
   original `seq` and does not deliver it again.
4. **At-least-once or exactly-once?** The client retries until acked (at-least-once on the wire);
   dedup by id makes the effect exactly-once.
5. **What if the ack is lost?** The client has no ack, so it resends the same id after the retry delay
   or on reconnect; the server dedups and acks again.
6. **Why a global `seq`?** One order for everything, so a client needs a single checkpoint
   (`last_seq`). Per-conversation counters would need one checkpoint per chat.
7. **What happens on reconnect?** Client sends `hello` with `last_seq` (and its token). Server replays
   `get_messages_since(user, last_seq)` and then sends `sync` with `up_to`.
8. **What if `last_seq` is higher than the server's latest?** (for example the database was reset) The
   server treats it as stale and replays everything instead of replaying nothing.
9. **How do you detect a dead client?** Ping every 15 s; a connection silent for 30 s is closed and
   removed. A new connection must say `hello` within 10 s. Sends have a 5 s timeout so one slow client
   cannot stall the others.
10. **How do you avoid leaking connections?** The registry cleanup is in a `finally` block, so it runs
    on disconnect, error or timeout.
11. **Why is the store behind an interface?** Four methods (`save_message`, `get_messages_since`,
    `resolve_recipients`, `last_seq`) let me test the router with an in-memory store and plug in D's
    SQLite store without changing the router.
12. **How do you enforce who may send?** The sender in a message must equal the user from `hello`;
    `store.can_send` checks permission (for example group membership). With `REQUIRE_AUTH=1` the token in
    `hello` must belong to that user.
13. **What does `REQUIRE_AUTH` change?** Off: any username may connect (the test scripts rely on it).
    On: a `hello` whose token is missing or belongs to another user is refused with `UNAUTHORIZED`.

## Performance questions
14. **What were the results?** Light load: about 1 ms average latency. In RAM the server reaches about
    11,000 msg/s with 0 loss; with the SQLite database on disk about 4,500 to 5,500 msg/s, because every
    message is written before it is acked and writes queue in one event loop.
15. **Where is the bottleneck?** The store write in the single event loop. A batch commit would raise
    throughput but would weaken "stored before ack" unless the ack waits for the batch.
16. **Limits of your measurements?** Loopback (no radio), load generator on the same laptop, single
    runs, so absolute numbers are optimistic; the trend is what matters.

## Integration questions
17. **How do the two protocols reach the same core?** `/ws/json` and `/ws` (CMP) each decode a frame
    into the same envelope and call `handle_incoming`; the CMP connection class encodes what the core
    sends. The core does not know which protocol a client uses, so a CMP client and a JSON client can
    talk to each other.
18. **What did you change in the client's design?** Served the client from the server (one port),
    routed each message to its own conversation, one `last_seq` per user (global seq).

## Be ready to say honestly
- No TLS, tokens and messages are plain on the local network.
- A single server process and a single event loop: no horizontal scaling.
- Storing before ack costs throughput, on purpose.
