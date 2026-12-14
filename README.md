# CSEN503 Chat: real-time client-server messaging

One laptop runs the server; phones and other laptops use the web client in a browser.

## What is in the repo
- `server/main.py`: FastAPI app. WebSocket JSON at `/ws/json`, CMP text protocol at `/ws`,
  REST + SSE endpoints, accounts/groups/history/metrics APIs, and the web client served at `/`.
- `server/core/`: connection manager and message router (ack, dedup, replay, heartbeat).
- `server/storage/`: SQLite store (messages, accounts, groups) and its API.
- `server/metrics/`: live metrics API and page.
- `client/`: the web client (login, conversation list, offline queue, QR code for phones).
- `bench/`: tests and the load test. `docs/`: contract, protocol, results, reports.

## Run (Windows PowerShell)
One command starts everything: the server and the web client use the same port.

```powershell
python -m pip install -r requirements.txt
python -m uvicorn server.main:app --host 0.0.0.0 --port 8082
```

Open `http://localhost:8082/`, create an account, and log in. Another device on the same
Wi-Fi or hotspot opens `http://<LAPTOP-IP>:8082/`. The "Open on phone" section of the page
shows this address as a QR code. Allow TCP 8082 in Windows Firewall:

```powershell
New-NetFirewallRule -DisplayName "CSEN503 chat 8082" -Direction Inbound -Protocol TCP -LocalPort 8082 -Action Allow
```

Optional settings (environment variables, set before starting the server):
- `CHAT_DB`: path of the SQLite database file (`:memory:` for a throw-away database).
- `REQUIRE_AUTH=1`: the server refuses a hello whose token does not belong to that user.
  Off by default so the test scripts, which send no token, still work.
- `LOG_MESSAGES=1`: print one `MSG` line per stored message, with its body as the server
  stores it (ciphertext for encrypted chats). `scripts/start_demo.ps1` turns it on.

## Tests
Stop any server you started by hand and close browser tabs pointing at it first,
because the test runner starts its own server on port 8082.

```powershell
python bench/run_all.py tests          # all tests, fresh server for each
python bench/run_all.py tests --slow   # also the 55 s heartbeat test
python bench/run_all.py load           # load sweep, SQLite in RAM
python bench/run_all.py load --disk    # load sweep, SQLite on disk
```

Single-client latency test from the browser (near vs far from the access point):
use the "Mark test" button and "Export latency CSV" in the page, then

```powershell
python bench/summarize_latency.py person-c-latency.csv
```

## Message reliability
- Every message has a client UUID. The server stores it before sending the ack and ignores a
  repeated id (at-least-once delivery plus dedup gives exactly-once effect).
- The server assigns a global increasing `seq`. The client remembers the highest `seq` it saw
  and sends it as `last_seq` in `hello`; the server replays everything newer.
- Unacked messages stay in a local queue and are resent with the same id after a reconnect.
- Heartbeat: ping every 15 s, a connection silent for 30 s is dropped. A new connection has
  10 s to send `hello`. Message bodies are limited to 4000 characters.

## Protocols
- Protocol 1: CMP, a compact text protocol over WebSocket (`/ws`), see `docs/PROTOCOL.md`.
- Protocol 2: JSON envelopes over WebSocket (`/ws/json`) and REST + Server-Sent Events.
- Details of the envelope and the endpoints: `docs/CONTRACT.md`.

## Additional features
Features 1 and 2 are the two graded ones. Feature 3 is a bonus. The design report is
[`docs/report.pdf`](docs/report.pdf); its source is `docs/report.html`, rebuilt with
`python scripts/build_report.py`.
1. **Accounts, persistent database, history across devices:** `/register` and `/login`
   (PBKDF2-hashed passwords, 7-day token); SQLite keeps every message, so `/history` and
   replay show the full conversation on any device and after a server restart.
   Code: `server/storage/`.
2. **Group chat:** create a group, add or remove members, send to `group:<id>`. A message is
   stored once and fanned out to online members; offline members get it by replay.
   Code: `server/storage/`, `server/core/router.py`.
3. **Symmetric end-to-end encryption (bonus):** see below and `docs/E2E.md`.

## End-to-end encryption (optional, per chat)
- Tap 🔓 Encrypt in a chat and type a passphrase agreed in person; every member does the same.
- Bodies are encrypted on the phone with XSalsa20-Poly1305 (TweetNaCl). The key comes from
  PBKDF2-HMAC-SHA512 and never leaves the phone, so the server only stores `enc2:...` ciphertext.
- Code: `client/e2e.js`. Details, limits and the demo: `docs/E2E.md`.
- Encrypted vs plain benchmark: open `/e2e-bench.html`. Self-test: `python bench/test_e2e.py`
  (needs Node.js).

Security: this is a coursework demo. Passwords are stored hashed, but there is no TLS. Do not
expose the server to the internet.
