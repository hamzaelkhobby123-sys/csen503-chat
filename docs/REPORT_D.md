## Additional functionality: accounts, persistent history, group chat, metrics (Member D)

**Extra feature 1: user accounts + persistent database + history across devices**
- SQLite database (`server/storage/sqlite_store.py`) behind the same 4-method storage interface as the in-memory store, so the router did not change.
- `/register` and `/login`: passwords hashed with PBKDF2-HMAC-SHA256 (200,000 rounds, random salt, constant-time compare); login returns a random token (7-day expiry) that the client sends in `hello` and in `Authorization: Bearer`.
- Messages survive a server restart. `seq` is the table's AUTOINCREMENT key, so it keeps increasing after a restart and clients' `last_seq` stays valid. `/history?with=bob` lets a phone that logs in for the first time load the whole conversation.
- `messages.id` is UNIQUE: a retried message cannot be stored twice, even when 20 copies race (tested), so the database itself enforces "no duplication".

**Extra feature 2: group chat**
- Groups and memberships live in the DB (`chat_groups`, `group_members`). A group message is stored ONCE with `to = "group:12"`.
- Fan-out: the router asks `resolve_recipients("group:12")` for the members and pushes to every online device. Offline members get it from replay: `get_messages_since` includes the user's groups.
- Rules: the creator is the owner; any member can add people; only the owner can remove others; anyone can leave; non-members get 404 on the group and its history.

**Server real-time metrics**
- `/metrics` (JSON) and `/metrics/live` (dashboard refreshed every second): connections, messages/sec, total messages, bytes in/out and frames per protocol (WS-JSON, WS-CMP, HTTP/SSE, REST), errors by code, uptime.
- Counted by an ASGI middleware that wraps the whole app, so the protocol adapters needed no changes; messages/sec comes from the store's seq counter, so retries are not double-counted.

**Comparison 1: in-memory vs database** (same laptop, A's load test, 50 clients x 100 msgs, ring traffic)

| Store | Load | Avg latency | p95 latency | Throughput | Loss / dups |
|---|---|---|---|---|---|
| In-memory (dict) | 1,000 msg/s | 4.99 ms | 7.32 ms | 986 msg/s | 0 / 0 |
| SQLite in RAM | 1,000 msg/s | 5.67 ms | 7.11 ms | 988 msg/s | 0 / 0 |
| SQLite on disk | 1,000 msg/s | 11.36 ms | 29.81 ms | 985 msg/s | 0 / 0 |
| In-memory (dict) | 5,000 msg/s | 4.51 ms | 6.41 ms | 4,589 msg/s | 0 / 0 |
| SQLite in RAM | 5,000 msg/s | 5.00 ms | 6.42 ms | 4,658 msg/s | 0 / 0 |
| SQLite on disk | 5,000 msg/s | 34.07 ms | 64.18 ms | 4,448 msg/s | 0 / 0 |

- SQL itself is cheap: SQLite in RAM is within 1 ms of the Python dict. The cost of persistence is the disk write that must finish before the ack (store-before-ack), and it grows under load because writes queue in the single event loop.
- Throughput is unchanged and there is still zero loss / zero duplication; the price of durable, restart-proof history is roughly +6 ms average at 1,000 msg/s.
- Store alone, no network (10,000 msgs): save median 0.4 us (dict), 7 us (SQLite RAM), 20 us (SQLite disk, WAL); replaying 400 messages takes 0.5 ms in every store.
- Possible improvement: batch several messages per commit (group commit) to cut the disk cost under heavy load.

**Comparison 2: group fan-out vs group size** (SQLite on disk, all members online, 30 msgs per size)

| Group size | Members to deliver to | Median fan-out time | p95 | Per member |
|---|---|---|---|---|
| 2 | 1 | 0.48 ms | 0.67 ms | 0.48 ms |
| 5 | 4 | 0.73 ms | 0.88 ms | 0.18 ms |
| 10 | 9 | 0.95 ms | 1.20 ms | 0.11 ms |
| 25 | 24 | 1.96 ms | 2.58 ms | 0.08 ms |
| 50 | 49 | 3.33 ms | 5.25 ms | 0.07 ms |

- Fan-out time grows linearly with group size (one send per member) while the per-member cost falls, because the message is stored once and only the sends repeat.
- Limits: localhost, load generator on the same laptop as the server, no Wi-Fi hop: best-case numbers.

- Note: the third protocol (TCP-CMD, raw TCP on port 9000, Member B / A) is not an HTTP request, so this ASGI middleware does not see it and /metrics does not list it. Its latency and byte counts are measured in docs/REPORT_B.md (bench/compare_protocols.py).
