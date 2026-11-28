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