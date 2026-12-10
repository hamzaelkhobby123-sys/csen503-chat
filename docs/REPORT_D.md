## Additional functionality: accounts, persistent history, group chat, metrics (Member D)

**Extra feature 1: user accounts + persistent database + history across devices**
- SQLite database (`server/storage/sqlite_store.py`) behind the same 4-method storage interface as the in-memory store, so the router did not change.
- `/register` and `/login`: passwords hashed with PBKDF2-HMAC-SHA256 (200,000 rounds, random salt, constant-time compare); login returns a random token (7-day expiry) that the client sends in `hello` and in `Authorization: Bearer`.
- Messages survive a server restart. `seq` is the table's AUTOINCREMENT key, so it keeps increasing after a restart and clients' `last_seq` stays valid. `/history?with=bob` lets a phone that logs in for the first time load the whole conversation.
- `messages.id` is UNIQUE: a retried message cannot be stored twice, even when 20 copies race (tested), so the database itself enforces "no duplication".

**Extra feature 2: group chat**
- Groups and memberships live in the DB (`chat_groups`, `group_members`). A group message is stored ONCE with `to = "group:12"`.
- Fan-out: the router asks `resolve_recipients("group:12")` for the members and pushes to every online device. Offline members get it from replay: `get_messages_since` includes the user's groups.
- Rules: the creator is the owner; any member can add people; only the owner can remove others; anyone can leave; only members can post to a group (`can_send`); non-members get 404 on the group and its history.

**Server real-time metrics**
- `/metrics` (JSON) and `/metrics/live` (dashboard refreshed every second): connections, messages/sec, total messages, bytes in/out and frames per protocol (WS-JSON, WS-CMP, HTTP/SSE, REST), errors by code, uptime.
- Counted by an ASGI middleware that wraps the whole app, so the protocol adapters needed no changes; messages/sec comes from the store's seq counter, so retries are not double-counted.

**Comparison 1: in-memory vs database** (demo laptop, `bench_store_d.py`, 10,000 messages, 50 users, store only, no network)

| Store | Save median | Save p95 | Saves/s | Replay 400 msgs | Duplicate (retry) |
|---|---|---|---|---|---|
| In-memory (Python dict) | 0.3 us | 0.5 us | 2,679,597 | 0.80 ms | 3.7 us |
| SQLite in RAM | 5.9 us | 11.7 us | 145,610 | 0.59 ms | 63.8 us |
| SQLite on disk (WAL) | 51.7 us | 105.3 us | 8,478 | 0.86 ms | 148.1 us |

- SQL itself is cheap: SQLite in RAM still does about 145,000 saves/s. The real cost of persistence is the disk write, about 9x slower than SQLite in RAM, and it is on every message's critical path because the server stores before it acks.
- About 8,500 disk saves/s is the ceiling of the store alone, which matches the full server on disk saturating at about 4,500-5,500 msg/s in the load tests (Section A): the rest of the time goes to JSON, WebSocket I/O and fan-out.
- Replay on reconnect is equally fast in all three stores (under 1 ms for 400 messages), so offline sync does not get slower with the database.
- Trade-off: the database gives durable, restart-proof history and DB-enforced dedup, at the cost of a lower throughput ceiling. Possible improvement: commit several messages at once (group commit) to cut the disk cost under heavy load.

**Comparison 2: group fan-out vs group size** (demo laptop, SQLite on disk, all members online, 30 messages per size)

| Group size | Members to deliver to | Median fan-out time | p95 | Per member |
|---|---|---|---|---|
| 2 | 1 | 0.34 ms | 0.49 ms | 0.339 ms |
| 5 | 4 | 0.49 ms | 0.82 ms | 0.123 ms |
| 10 | 9 | 0.74 ms | 1.34 ms | 0.082 ms |
| 25 | 24 | 1.28 ms | 1.56 ms | 0.053 ms |
| 50 | 49 | 2.79 ms | 9.28 ms | 0.057 ms |

- Fan-out time grows about linearly with group size: roughly 0.05 ms per extra recipient after size 10. The message is stored once; only the sends repeat, so the cost per member falls and then levels off.
- The p95 of 9.28 ms at size 50 comes from only 30 samples, so a single slow send moves it; the median (2.79 ms) is the reliable figure.
- Limits: localhost, load generator on the same laptop as the server, no Wi-Fi hop: best-case numbers.
