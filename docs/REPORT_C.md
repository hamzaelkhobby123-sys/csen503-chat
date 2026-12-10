# Member C — browser client reliability and integration notes

## Implemented in this snapshot
- Removed the hard-coded private IP from both browser clients. They infer host
  from the page URL, choose `ws`/`wss`, and accept `?wsPort=` override.
- Main client supports `?user=` and `?to=` identity/recipient overrides.
- Browser history and offline queue are namespaced per user in localStorage.
- Incoming rendering uses DOM `textContent` (no HTML interpretation).
- Outgoing messages remain queued until ACK; the retry loop resends the original
  ID every 2.5 seconds, including after reconnect.
- ACKs attach server sequence numbers to locally-rendered outgoing messages.
- History is deduplicated, updated in place on replay, sorted by sequence, and
  capped at 1000 locally retained messages.
- Main client sends hello with persisted `last_seq`, waits for sync before
  initial pending-message flush, and responds to server pings.
- Test-user client no longer uses `innerHTML` for untrusted server content and
  responds to application-level heartbeat pings.
- Server now validates `hello.last_seq` and replays only user-related messages
  with `seq > last_seq` (fallback to zero only when field absent).
- README and contract now describe actual checked-in transport and startup
  commands, and explicitly identify missing features instead of claiming them.

## Verified
- SQLite adapter contract and restart persistence test (run `python bench/test_sqlite_store.py`).
- Python compileall completed for `server` and `bench`.
- Store contract passed.
- `bench/test_basic.py`: delivery+ACK, duplicate retry idempotence, and offline
  replay after sequence checkpoint passed.
- `bench/test_malformed.py`: malformed frames and oversized messages rejected
  while connection remains usable.
- `bench/test_kill.py`: abrupt disconnect cleanup, unaffected clients, offline
  storage/replay passed.
- `bench/test_hello_timeout.py`: no-hello connection closed after timeout.
- Heartbeat benchmark could not be conclusively completed in the execution
  environment due the long-running command being cut off; run it locally before
  claiming it passed.

## Known limits / follow-up
- Memory backend remains the default and loses history on restart; opt-in SQLite backend now persists messages across restarts.
- Browser data is per browser profile/device and is not encrypted at rest.
- Client auth/token validation is not implemented; username is a protocol field,
  not proof of identity.
- REST/SSE transport, registration/login authentication, and group messaging are still absent from this snapshot and require separate implementation.
- Perform a two-device LAN test using the host LAN IP and chosen ports; network
  firewall and hotspot isolation can block peer access.
