# Demo runbook (5 minutes)

## Before the demo (do at least 30 minutes earlier)
1. Laptop on the phone hotspot (or the agreed Wi-Fi). Find its IP: `ipconfig`, look for the
   IPv4 address of the Wi-Fi adapter. Write it down: ______
2. Firewall rule for TCP 8082 exists (see README).
3. Stop old servers: `Get-Process python | Stop-Process -Force`
4. Fresh database for the demo: `$env:CHAT_DB = "demo.sqlite3"` (delete the old file first
   if you want a clean start).
5. Start the server (terminal 1):
   `python -m uvicorn server.main:app --host 0.0.0.0 --port 8082`
6. Check from the phone browser: `http://<IP>:8082/health` shows `{"status":"ok"...}`.
7. Create the demo accounts on the laptop page (`alice`, `bob`) and one on the phone (`carol`);
   create a group `demo` with all three. Keep these tabs logged in.
8. Second terminal ready for the kill demo and the metrics page open:
   `http://<IP>:8082/metrics/live` (or the metrics page path D documented).
9. Phone charged, brightness up, screen timeout long, airplane-mode toggle located.

## Script
| Time | Say / do |
|---|---|
| 0:00 | One sentence: one laptop is the server, phones are clients. Show the architecture in one sentence. |
| 0:30 | Phone opens the address (scan the QR shown on the laptop page). Log in as `carol`. |
| 1:00 | Laptop `alice` -> phone `carol`: message arrives instantly, shows "Delivered" with a `seq`. |
| 1:30 | Group `demo`: one message, appears on all three screens. |
| 2:00 | Reliability: turn Wi-Fi off on the phone, send 2 messages from `alice` to `carol`, turn Wi-Fi on: they appear in order (replay from `last_seq`), no duplicates. |
| 3:00 | Offline sender: on the phone with Wi-Fi off, send a message (shows "Pending", queue 1), turn Wi-Fi on: it is delivered once. |
| 3:45 | Metrics page: latency and throughput; mention the load test results (RAM vs disk) from the report. |
| 4:30 | Wrap up: two protocols (CMP and JSON), features, where to read more (repo, report). |

## If something goes wrong
- Phone cannot open the page: same network? firewall rule? hotspot "client isolation" on? Use the laptop's second browser as a second user.
- Server will not start (port busy): `Get-Process python | Stop-Process -Force`, start again.
- A user cannot log in after a database reset: create the account again.
- Never say "it worked yesterday": show the tests instead (`python bench/run_all.py tests`, 7 pass).

## Questions each member should be ready for
- What happens if the ack is lost? (client resends the same id, server dedups, acks again)
- How does a client catch up after being offline? (`last_seq` in hello, replay of newer messages)
- Why is `seq` global and stored before the ack? (ordering and no loss on a crash)
- Why is disk slower than RAM in the load test? (a disk write before every ack, one event loop)
