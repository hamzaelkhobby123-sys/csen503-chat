# Web client: reliability, conversations and phone access

Authors: reliability logic and rendering by C; login screen, conversation list, one-port
serving and QR code by A (branch `client-extras`). See the git history for the exact commits.

## What the client does
- Runs in any phone or laptop browser; the server serves it at `/`, on the same port as the
  WebSocket and the REST API, so the page needs no configuration.
- Login screen: create account / log in against the server's account API; the token is sent in
  the `hello` frame and as a Bearer header for REST calls. The session survives a page reload.
- Conversation list: one chat per contact or group, each with its own log, last-message
  preview and unread counter. Groups are created in the page and addressed as `group:N`.
- Two transports selectable in the page: WebSocket / JSON, and REST + Server-Sent Events.

## Reliability on the client side
- Each message gets a UUID. It stays in a local queue until the server's ack arrives; the
  same id is resent after a reconnect, so a retry never creates a duplicate.
- The highest server `seq` seen is stored once per user (the server's `seq` is global) and
  sent as `last_seq` in `hello`; the server replays what was missed while offline.
- History is stored per user in `localStorage`, deduplicated by id, updated in place on replay
  and sorted by `seq`.
- Reconnect uses exponential backoff (1 s up to 15 s); the client answers server pings.
- Incoming text is rendered with `textContent`, so a message can never inject HTML.
- Each incoming message is filed under its own conversation (group messages under the group,
  direct messages under the sender), not under whichever chat happens to be open.

## Measurement: near vs far from the access point
- Method: log in on a phone over the laptop's hotspot or Wi-Fi, send N messages standing
  next to the access point ("Mark test: NEAR AP"), then repeat far away or behind a wall
  ("FAR AP"). The page records the send-to-ack time of every message and exports it as CSV;
  `bench/summarize_latency.py` produces the table below.
- Results: TODO, fill in from the real run. Do not copy numbers from anywhere else.

| Condition | n | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) |
|---|---|---|---|---|---|
| NEAR AP | TODO | TODO | TODO | TODO | TODO |
| FAR AP | TODO | TODO | TODO | TODO | TODO |

- Reading the result: ack time includes the radio hop, so it grows with distance and
  retransmissions; the loopback numbers in the server section show the cost without the radio.

## Limits
- `localStorage` is per browser profile and not encrypted.
- No TLS: tokens and messages travel in clear text on the local network.
- The REST + SSE transport depends on the HTTP endpoints; its latency is compared with
  WebSocket in the protocol section, not here.
- Behaviour on very large histories (over 1000 messages in one chat) was not measured.
