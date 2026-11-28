# server/core: connection manager, router, reliability (Member A)

- `conn_manager.py`: `Conn` wraps a socket (send with 5 s timeout, close); `ConnectionManager` maps user_id to a set of live connections.
- `router.py`: `handle_incoming(env, conn)` handles hello, msg, ping, pong. For msg: validate, store, ack, then deliver to online recipients.
- `store_memory.py`: temporary in-memory store (save_message, get_messages_since, resolve_recipients, last_seq); D's SQLite store has the same four methods.
- Reliability: client UUID dedup, global seq, ack after store, replay on hello with last_seq.
- Failure handling: try/except around socket I/O, registry cleanup in `finally`, heartbeat (ping every 15 s, drop after 30 s of silence).
- Run the server: `uvicorn server.main:app --host 0.0.0.0 --port 8000`
- Tests (server running, restart between runs): `bench/test_basic.py`, `test_kill.py`, `test_malformed.py`, `test_heartbeat.py`; `bench/test_store_contract.py` needs no server.
- Load test: `python bench/load_test.py <clients> <msgs_per_client> [delay]`; results in `docs/RESULTS.md`.