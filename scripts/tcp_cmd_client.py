"""Tiny interactive TCP-CMD client for the demo (a laptop terminal; phones cannot open raw TCP).

python scripts/tcp_cmd_client.py <user> <password> [host] [http_port] [tcp_port]

It logs in on the web server first (POST /login, the same accounts as the web page) to get
a token, then opens the TCP-CMD connection with  LOGIN <user> 0 <token>.
Use  -  as the password when the server runs without REQUIRE_AUTH (no login needed).

Type  to:text  to send (for example  bob:hello there  or  group:1:hi all).
Incoming messages are printed as they arrive. An empty line quits.
"""
import asyncio, json, sys, urllib.request, uuid

user = sys.argv[1] if len(sys.argv) > 1 else "tcpuser"
password = sys.argv[2] if len(sys.argv) > 2 else "-"
host = sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1"
http_port = int(sys.argv[4]) if len(sys.argv) > 4 else 8082
port = int(sys.argv[5]) if len(sys.argv) > 5 else 9000

def get_token():
    if password == "-":
        return None
    req = urllib.request.Request(
        f"http://{host}:{http_port}/login",
        data=json.dumps({"username": user, "password": password}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r)["token"]
    except Exception as e:
        sys.exit(f"login failed ({e}). Is the account created and the password right?")

async def reader_task(r, w):
    while True:
        line = (await r.readline()).decode().rstrip("\r\n")
        if not line:
            print("\n<connection closed>"); return
        if line == "* PING":
            w.write(b"PONG\r\n"); await w.drain()
        elif line.startswith("* MSG "):
            p = line.split()                      # * MSG id from to seq ts len
            body = (await r.readexactly(int(p[-1]) + 2))[:-2].decode()
            print(f"\n[{p[3]} -> {p[4]} seq {p[5]}] {body}")
        else:
            print(f"\n<{line}>")

async def main():
    token = get_token()
    r, w = await asyncio.open_connection(host, port)
    w.write((f"LOGIN {user} 0" + (f" {token}" if token else "") + "\r\n").encode()); await w.drain()
    asyncio.create_task(reader_task(r, w))
    loop = asyncio.get_running_loop()
    print(f"connected as {user} on {host}:{port}. Type  to:text  (empty line quits)")
    while True:
        line = (await loop.run_in_executor(None, sys.stdin.readline)).strip()
        if not line: break
        if line.startswith("group:"):             # group:1:hello -> to=group:1
            gid, _, text = line[6:].partition(":"); to = "group:" + gid
        else:                                     # bob:hello -> to=bob
            to, _, text = line.partition(":")
        if not to or not text: continue
        body = text.encode()
        w.write(f"SEND {uuid.uuid4()} {to} {len(body)}\r\n".encode() + body + b"\r\n"); await w.drain()
    w.write(b"QUIT\r\n"); await w.drain(); w.close()

try:
    asyncio.run(main())
except KeyboardInterrupt:
    pass
