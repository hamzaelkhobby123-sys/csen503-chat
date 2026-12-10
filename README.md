# CSEN503 Chat — local development

## Components currently present
- FastAPI WebSocket server (`server/main.py`, `/ws/json`)
- In-memory default store and optional SQLite persistence (`server/core/store_memory.py`, `server/storage/sqlite_store.py`)
- Browser clients (`client/index.html`, `client/testuser.html`)
- Reliability / protocol benchmarks in `bench/`

> SQLite persistence is available as an opt-in backend. REST/SSE, account
> authentication, and group-membership implementation are not included here.
> The default memory store loses messages when the server process restarts.

## Run locally (Windows PowerShell)

Terminal 1 — server:
```powershell
python -m pip install -r requirements.txt
$env:CHAT_STORE = "sqlite"  # optional: persist messages across restarts
$env:CHAT_DB_PATH = "chat_messages.sqlite3"
python -m uvicorn server.main:app --host 0.0.0.0 --port 8081
```

Terminal 2 — browser client:
```powershell
python -m http.server 8080 --directory client
```

Open `http://localhost:8080/`. By default, the client uses WebSocket port 8081
when served from port 8080. It uses the current page hostname, so another device
on the same Wi-Fi can open `http://<SERVER-LAN-IP>:8080/` rather than a
hard-coded laptop IP. Ensure Windows Firewall permits the chosen TCP ports.

The primary client defaults to `mariam` sending to `testuser`. Configure identity
and recipient with query parameters, e.g.:
`http://localhost:8080/?user=alice&to=bob&wsPort=8081`

The test-user page defaults to `testuser` sending to `mariam`:
`http://localhost:8080/testuser.html?wsPort=8081`

Use `wsPort` to override the inferred WebSocket port. On HTTPS pages the client
uses `wss`; on HTTP it uses `ws`.

## Automated checks

Start the server on port 8000 for the bundled benchmark scripts (they target
`ws://localhost:8000/ws/json`):

```powershell
python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

In another terminal, from the repository root:
```powershell
python -m compileall -q server bench
python bench/test_store_contract.py
python bench/test_basic.py
python bench/test_malformed.py
python bench/test_kill.py
python bench/test_hello_timeout.py
python bench/test_heartbeat.py
```

`test_heartbeat.py` waits about 55 seconds. `bench/load_test.py` accepts
`<clients> <messages-per-client> [delay-seconds]`, for example:
`python bench/load_test.py 10 50 0.01`.

## Persistence options

Memory is the default. To enable SQLite persistence in Windows PowerShell,
set `CHAT_STORE=sqlite` before launching the server; `CHAT_DB_PATH` can point
to a desired database file. SQLite uses unique message IDs and a monotonic
sequence. Keep database files out of public commits if they contain private
chat content.

## Message reliability behavior
- Browser persists local history and pending outgoing messages per user in
  `localStorage`.
- Outgoing retries reuse the original message ID until an ACK is received.
- Server deduplicates IDs, ACKs retries with the original sequence, and avoids
  duplicate delivery.
- Client sends its sequence checkpoint during hello; server replays only
  messages involving that user with a greater sequence.
- Message bodies are limited to 4000 characters.

## HTTP API (Person C integration)
The server additionally exposes REST/SSE endpoints: `POST /send`, `GET /sync?user=...&since=...`, `GET /events?user=...` (SSE), `GET /history?user=...&with_=...&since=...`, account demo endpoints `POST /register` and `/login`, group endpoints `POST /groups` and `POST /groups/{id}/members?username=...`, and `GET /metrics`. For the JSON history filter, the query parameter is `with_` (underscore).

**Security note:** accounts/tokens/group registry are in-memory prototype state and several read/send endpoints do not enforce authentication. Do not expose this demo server to the public internet. Enable SQLite message persistence with `CHAT_STORE=sqlite` and optionally `CHAT_DB_PATH=...`.
