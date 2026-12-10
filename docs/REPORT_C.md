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
- Results (phone to laptop over the laptop's network, 30 messages per condition, one session):
  the median ack time was about 15 ms in both conditions (near 14.5 ms, far 15.0 ms). The
  means (28.2 ms and 27.9 ms) and the 95th percentiles (102 ms and 89 ms) were also similar,
  so we measured no distance effect at the far position we could reach.

| Condition | n | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) |
|---|---|---|---|---|---|
| NEAR AP | 30 | 28.2 | 14.5 | 102.0 | 117.0 |
| FAR AP | 30 | 27.9 | 15.0 | 89.0 | 94.0 |

- Reading the result: the server adds about 1 ms (loopback tests), so most of the 15 ms is the
  radio hop and the browser. The mean is about twice the median, i.e. a few messages take
  90 to 117 ms; this tail is probably Wi-Fi retransmission or phone power saving (not tested).
  With only 30 samples per condition, one session and one far location, differences of a few
  milliseconds are within noise. A weaker signal (more walls or distance) was not tested.

## Limits
- `localStorage` is per browser profile and not encrypted.
- No TLS: tokens and messages travel in clear text on the local network.
- The REST + SSE transport depends on the HTTP endpoints; its latency is compared with
  WebSocket in the protocol section, not here.
- Behaviour on very large histories (over 1000 messages in one chat) was not measured.
