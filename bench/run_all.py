"""One-command runner. Starts a FRESH server for every test, so nothing carries over.

python bench/run_all.py tests          all tests (skips the 55 s heartbeat test)
python bench/run_all.py tests --slow   also runs test_heartbeat.py
python bench/run_all.py load           load tests, prints a Markdown table for docs/RESULTS.md
python bench/run_all.py load --disk    same, but SQLite on disk instead of in RAM

The port comes from bench/common.py (URL), so it always matches the other tests.
Stop your own server and close browser tabs on that port before running.
"""
import ast, os, socket, subprocess, sys, tempfile, time, urllib.request
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from common import URL  # noqa: E402

PORT = urlparse(URL).port
TCP_PORT = int(os.getenv("TCP_CMD_PORT", "9000"))     # Protocol 3 (TCP-CMD) listener
SERVER_TESTS = ["test_basic.py", "test_malformed.py", "test_kill.py", "test_hello_timeout.py"]
NO_SERVER_TESTS = [
    ("test_store_contract.py", ["server.storage.sqlite_store:SqliteStore"]),
    ("test_sqlite_store.py", []),
    ("test_storage_d.py", []),
    ("test_e2e.py", []),        # client end-to-end encryption (needs Node.js, else SKIP)
]
LOAD_RUNS = [(2, 50, 0.01), (10, 50, 0.01), (50, 50, 0.01), (100, 50, 0.01),
             (100, 50, 0), (200, 50, 0), (500, 20, 0)]

def ensure_port_free():
    """Stop with a clear message if something already listens on PORT or TCP_PORT."""
    for port in (PORT, TCP_PORT):
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(
                    f"Port {port} is already in use. Stop your own server and close "
                    f"browser tabs that point at it, then run this again.")

class Server:
    """Context manager: a fresh uvicorn on PORT with an empty database."""

    def __init__(self, db=":memory:"):
        self.db = db

    def __enter__(self):
        # REQUIRE_AUTH=0: a value left in your terminal must never break the tests.
        env = {**os.environ, "CHAT_DB": self.db, "REQUIRE_AUTH": "0"}
        self.p = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server.main:app", "--host", "127.0.0.1",
             "--port", str(PORT)], cwd=ROOT, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1)
                return self
            except Exception:
                time.sleep(0.25)
        self.p.kill()
        raise SystemExit(f"server did not start on port {PORT} (is the port already in use?)")

    def __exit__(self, *a):
        self.p.terminate()
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()

def run_py(args, timeout=180):
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True,
                          text=True, timeout=timeout)

def report(name, r, results):
    ok = r.returncode == 0
    results.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        print("      " + "\n      ".join((r.stdout + r.stderr).strip().splitlines()[-6:]))

def tests(slow):
    ensure_port_free()
    results = []
    names = SERVER_TESTS + (["test_heartbeat.py"] if slow else [])
    for t in names:
        with Server():
            report(t, run_py([f"bench/{t}"]), results)
    for t, args in NO_SERVER_TESTS:
        report(t, run_py([f"bench/{t}", *args]), results)
    if os.path.exists(os.path.join(HERE, "test_api_d.py")):  # D: port now comes from common.py
        with Server():
            report("test_api_d.py", run_py(["bench/test_api_d.py"]), results)
    if os.path.exists(os.path.join(HERE, "test_http_tcp.py")):  # Protocol 2 (HTTP+SSE) and 3 (TCP-CMD)
        with Server():
            report("test_http_tcp.py",
                   run_py(["bench/test_http_tcp.py", str(PORT), str(TCP_PORT)]), results)
    for d in ("bench", "tests"):  # B's CMP tests: bench/ (new) or tests/ (old)
        codec = os.path.join(ROOT, d, "test_codec_cmp.py")
        if os.path.exists(codec):
            report(f"{d}/test_codec_cmp.py", run_py([f"{d}/test_codec_cmp.py"]), results)
            with Server():
                report(f"{d}/test_cmp_live.py",
                       run_py([f"{d}/test_cmp_live.py", f"ws://127.0.0.1:{PORT}/ws"]), results)
            break
    bad = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} passed"
          + (f"  FAILED: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0

def load(disk):
    ensure_port_free()
    label = "SQLite on disk" if disk else "SQLite in RAM"
    rows = []
    for n, m, delay in LOAD_RUNS:
        db = os.path.join(tempfile.mkdtemp(), "load.db") if disk else ":memory:"
        with Server(db):
            r = run_py(["bench/load_test.py", str(n), str(m), str(delay)], timeout=300)
        line = [l for l in r.stdout.splitlines() if l.startswith("{")]
        if not line:
            print(f"load run {n}x{m} failed:\n{(r.stdout + r.stderr)[-400:]}")
            continue
        rows.append((n, m, delay, ast.literal_eval(line[-1])))
        print(f"done: {n} clients, {m} msgs, delay {delay}", flush=True)
    print(f"\n### Load test, router + {label} (fresh server per run, loopback, 1 generator process)\n")
    print("| Clients | Msgs/client | Send delay | Sent | Received | Loss | Dups | Avg latency | p95 latency | Throughput |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for n, m, d, x in rows:
        print(f"| {n} | {m} | {d} s | {x['sent']} | {x['received']} | {x['loss_pct']}% | {x['dups']} | "
              f"{x['avg_ms']} ms | {x['p95_ms']} ms | {x['msgs_per_sec']} msg/s |")
    return 0

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "tests"
    if mode == "tests":
        sys.exit(tests("--slow" in sys.argv))
    if mode == "load":
        sys.exit(load("--disk" in sys.argv))
    raise SystemExit(__doc__)
