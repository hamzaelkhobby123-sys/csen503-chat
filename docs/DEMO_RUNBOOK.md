# Demo runbook (5 minutes)

## Before the demo (do at least 30 minutes earlier)
1. Laptop on the agreed network (phone hotspot, or the laptop's own hotspot). Close every old
browser tab on port 8082.
2. Firewall rule for TCP 8082 exists (see README).
3. Stop old servers: `Get-Process python | Stop-Process -Force`
4. Fresh database for the demo: delete the old file first (`Remove-Item demo.sqlite3`).
5. Start the server (terminal 1): `.\scripts\start_demo.ps1`
It sets `REQUIRE_AUTH=1` and `CHAT_DB=demo.sqlite3`, refuses to start if port 8082 is busy,
and prints two addresses: the laptop URL and the phone URL. Write the phone IP down: ______
6. Check from the phone browser: `http://<IP>:8082/health` shows `{"status":"ok"...}`.
7. Create the demo accounts on the laptop page (`alice`, `bob`) and one on the phone (`carol`);
create a group `demo` with all three. Keep these tabs logged in.
8. Second terminal ready for the kill demo, and the metrics page open on the laptop:
`http://<IP>:8082/metrics/live` (same IP and port as the phones, the IP printed by
`start_demo.ps1`; if the laptop shares its own hotspot this is usually `192.168.137.1`).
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
| 3:45 | Metrics page (`/metrics/live`): latency and throughput; mention the load test results (RAM vs disk) from the report. |
| 4:30 | Wrap up: two protocols (see the report), features, where to read more (repo, report). |

## If something goes wrong
- Phone cannot open the page: same network? firewall rule? hotspot "client isolation" on? Use the laptop's second browser as a second user.
- Server will not start (port busy): `Get-Process python | Stop-Process -Force`, start again.
- A user cannot log in after a database reset: create the account again (accounts live in the database).
- Never say "it worked yesterday": show the tests instead (`python bench/run_all.py tests`, 10 pass). Close all browser tabs on 8082 first, or the connection counts in the tests will be off.

## Questions each member should be ready for
- What happens if the ack is lost? (client resends the same id, server dedups, acks again)
- How does a client catch up after being offline? (`last_seq` in hello, replay of newer messages)
- Why is `seq` global and stored before the ack? (ordering and no loss on a crash)
- Why is disk slower than RAM in the load test? (a disk write before every ack, one event loop; the store alone takes about 52 us per save on disk versus about 6 us for SQLite in RAM)

## Extra step: third protocol (TCP-CMD)
1. Optional, only for another machine: allow the port once, in an admin PowerShell: New-NetFirewallRule -DisplayName 'chat tcp-cmd 9000' -Direction Inbound -Protocol TCP -LocalPort 9000 -Action Allow
2. In the repo folder with the venv active: python scripts\tcp_cmd_client.py alice <password> 127.0.0.1
3. Type bob:hello from raw tcp and press Enter. Expect a line 200 ACK <id> <seq>, and bob's page shows the message.
4. An empty line quits. Missed messages are replayed on login (* MSG ... then * SYNC).

Before the real demo: delete demo.sqlite3, register all accounts with ONE password, open each phone in a private tab.

## Extra step: end-to-end encryption (details in docs/E2E.md)
1. Keep the start_demo.ps1 terminal visible: each message prints a `MSG #seq from -> to ... 'body'` line.
2. A and B open their chat, tap 🔓 Encrypt, and type the same passphrase (agreed aloud, never sent). Show that the "Key check" codes match.
3. A sends a message with special characters. B shows the text; the terminal shows `ENCRYPTED ... 'enc2:...'`.
4. Turn encryption off on both and send again: the terminal now shows the readable text.
5. Be ready to say: the key comes from PBKDF2-HMAC-SHA512 on each phone; the cipher is XSalsa20-Poly1305 (TweetNaCl secretbox) with a random nonce per message; the server never sees the passphrase or the key.
