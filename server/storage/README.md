# server/storage and server/metrics (Member D)

| File | What it does |
|---|---|
| `storage/sqlite_store.py` | `SqliteStore`: messages, users, tokens, groups. Same 4 methods as A's `MemoryStore` plus accounts/groups/history. |
| `storage/db.py` | The ONE shared store instance (router + HTTP API). DB file = `$CHAT_DB`, default `chat.db`. |
| `storage/api.py` | `/register /login /logout /me /users /history /groups...` (FastAPI router). |
| `metrics/metrics.py` | Counters + `MetricsMiddleware` (counts frames/bytes per protocol, errors). |
| `metrics/api.py` | `GET /metrics` (JSON) and `GET /metrics/live` (dashboard). |

**Schema:** `users(username PK, pw_hash, salt)`, `tokens(token PK, username)`,
`messages(seq PK AUTOINCREMENT, id UNIQUE, sender, recipient, body, ts)`,
`chat_groups(id, name, owner)`, `group_members(group_id, username)`.

**Why it's correct**
- `seq` = `INTEGER PRIMARY KEY AUTOINCREMENT`: the DB assigns the global increasing number and never reuses one, even after a restart.
- `id UNIQUE`: a retried message hits the constraint; we return the original row (same seq) -> `is_new=False`. Works even for concurrent retries.
- Commit happens inside `save_message`, so the message is on disk before A sends the ack.
- Group messages are stored once with `recipient = "group:12"`; `get_messages_since` joins `group_members`, so replay covers groups; `resolve_recipients` gives the router the member list for fan-out.
- Passwords: PBKDF2-HMAC-SHA256, 200k rounds, random 16-byte salt, constant-time compare (Python stdlib, no extra package). Tokens: `secrets.token_urlsafe(32)`, 7-day expiry.
- One sqlite connection shared by the asyncio loop and FastAPI's threads, guarded by a lock.

**Tests**
```
python bench/test_store_contract.py server.storage.sqlite_store:SqliteStore   # A's acceptance test
python bench/test_storage_d.py        # accounts, groups, history, concurrent retries, restart
python bench/test_api_d.py            # server running: HTTP API + WS group fan-out
python bench/bench_store_d.py 10000   # in-memory vs SQLite, no network
python bench/bench_groups_d.py        # server running with SqliteStore: fan-out vs group size
```
