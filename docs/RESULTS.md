# Load test results (Member A)

Setup: localhost test, load generator on the same laptop as the server, JSON over
WebSocket (/ws/json), in-memory store, 50 messages per client, 10 ms send interval.
Each client sends to the next client in a ring. Latency = receive time - send time.
Server restarted before every run.

| Clients | Sent | Received | Loss | Dups | Avg latency | p95 latency | Throughput |
|---|---|---|---|---|---|---|---|
| 2 | 100 | 100 | 0% | 0 | 0.65 ms | 0.94 ms | 130 msg/s |
| 10 | 500 | 500 | 0% | 0 | 0.85 ms | 1.12 ms | 654 msg/s |
| 50 | 2,500 | 2,500 | 0% | 0 | 3.39 ms | 5.37 ms | 3,221 msg/s |
| 100 | 5,000 | 5,000 | 0% | 0 | 8.75 ms | 36.21 ms | 7,746 msg/s |
### Stress runs (send delay 0: all messages sent as fast as possible)

| Clients | Sent | Received | Loss | Dups | Avg latency | p95 latency | Throughput |
|---|---|---|---|---|---|---|---|
| 100 | 5,000 | 5,000 | 0% | 0 | 52.6 ms | 75.4 ms | 12,585 msg/s |
| 200 | 10,000 | 10,000 | 0% | 0 | 93.6 ms | 130.4 ms | 13,890 msg/s |
| 500 | 10,000 | 10,000 | 0% | 0 | 207.1 ms | 296.9 ms | 10,936 msg/s |

Notes: latency here is queueing delay under a burst, not steady-state latency. The load
generator is one Python process on the same laptop as the server.
Notes:
- Acks equal messages sent in every run (no lost acks).
- Best-case numbers: no Wi-Fi hop, and the load generator competes with the server for CPU.
- Throughput rises because offered load rises with client count; it is not the server's maximum.

Re-run the same table after D's SQLite store is plugged in (in-memory vs DB comparison).

# In-memory vs database and group fan-out (Member D)

Setup: localhost, A's load_test.py (50 clients x 100 msgs, ring), server restarted per run.
"SQLite on disk" = router using SqliteStore with a WAL database file.

| Store | Send delay | Avg latency | p95 latency | Throughput | Loss | Dups |
|---|---|---|---|---|---|---|
| In-memory (dict) | 50 ms | 4.99 ms | 7.32 ms | 986 msg/s | 0% | 0 |
| SQLite in RAM | 50 ms | 5.67 ms | 7.11 ms | 988 msg/s | 0% | 0 |
| SQLite on disk | 50 ms | 11.36 ms | 29.81 ms | 985 msg/s | 0% | 0 |
| In-memory (dict) | 10 ms | 4.51 ms | 6.41 ms | 4,589 msg/s | 0% | 0 |
| SQLite in RAM | 10 ms | 5.00 ms | 6.42 ms | 4,658 msg/s | 0% | 0 |
| SQLite on disk | 10 ms | 34.07 ms | 64.18 ms | 4,448 msg/s | 0% | 0 |

Store only (bench_store_d.py, 10,000 msgs): save median 0.4 us dict / 7.0 us SQLite RAM / 19.6 us SQLite disk;
replay of 400 msgs 0.5-0.6 ms for all three.

Group fan-out (bench_groups_d.py, SQLite on disk, all members online, 30 msgs per size):

| Group size | Median | p95 | Per member |
|---|---|---|---|
| 2 | 0.48 ms | 0.67 ms | 0.48 ms |
| 5 | 0.73 ms | 0.88 ms | 0.18 ms |
| 10 | 0.95 ms | 1.20 ms | 0.11 ms |
| 25 | 1.96 ms | 2.58 ms | 0.08 ms |
| 50 | 3.33 ms | 5.25 ms | 0.07 ms |

Note: D's runs were measured on a Linux VM on Asem's laptop; re-run on the demo laptop before the final report.


## Router + D's SqliteStore (integrate-d branch, run with bench/run_all.py load)
Fresh server per run, loopback, one load-generator process on the same laptop. Single runs.
Server includes D's metrics middleware and the can_send check, so the dict column
(measured before the merge) is not a controlled comparison.

| Clients | Msgs/client | Send delay | Store | Avg latency | p95 latency | Throughput | Loss / dups |
|---|---|---|---|---|---|---|---|
| 2 | 50 | 10 ms | RAM | 0.57 ms | 0.69 ms | 130 msg/s | 0 / 0 |
| 2 | 50 | 10 ms | disk | 0.83 ms | 1.06 ms | 131 msg/s | 0 / 0 |
| 10 | 50 | 10 ms | RAM | 1.01 ms | 1.48 ms | 648 msg/s | 0 / 0 |
| 10 | 50 | 10 ms | disk | 1.76 ms | 3.08 ms | 646 msg/s | 0 / 0 |
| 50 | 50 | 10 ms | RAM | 3.39 ms | 4.96 ms | 3,240 msg/s | 0 / 0 |
| 50 | 50 | 10 ms | disk | 35.16 ms | 50.62 ms | 4,293 msg/s | 0 / 0 |
| 100 | 50 | 10 ms | RAM | 42.0 ms | 59.97 ms | 8,693 msg/s | 0 / 0 |
| 100 | 50 | 10 ms | disk | 239.73 ms | 423.43 ms | 4,950 msg/s | 0 / 0 |
| 100 | 50 | none | RAM | 93.61 ms | 142.12 ms | 11,344 msg/s | 0 / 0 |
| 100 | 50 | none | disk | 308.57 ms | 547.59 ms | 5,442 msg/s | 0 / 0 |
| 200 | 50 | none | RAM | 194.27 ms | 281.97 ms | 10,648 msg/s | 0 / 0 |
| 200 | 50 | none | disk | 666.04 ms | 1196.91 ms | 5,023 msg/s | 0 / 0 |
| 500 | 20 | none | RAM | 354.24 ms | 539.75 ms | 7,594 msg/s | 0 / 0 |
| 500 | 20 | none | disk | 816.27 ms | 1425.12 ms | 4,579 msg/s | 0 / 0 |