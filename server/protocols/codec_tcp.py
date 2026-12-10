"""TCP-CMD codec: Protocol 3, a command-line protocol over a raw TCP socket.

Client -> server (one command per line, lines end with CRLF):
    LOGIN <user> <last_seq> [token]
    SEND <id> <to> <len>          followed by exactly <len> bytes of body, then CRLF
    PING | PONG | QUIT
Server -> client:
    200 ACK <id> <seq>                          a SEND was stored
    * MSG <id> <from> <to> <seq> <ts> <len>     a message, followed by <len> bytes and CRLF
    * SYNC <up_to>                              replay finished
    * PING | * PONG
    4xx ERR <CODE> <detail>                     an error (the connection stays open)

The body is length-prefixed raw bytes, so it never needs escaping and may hold
any characters, including line breaks. Pure functions, no I/O.
"""
import re
import time

from .codec_cmp import ID_RE, MAX_BODY, MAX_TOKEN, TO_RE, USER_RE, ProtocolError

MAX_LINE = 512
MAX_BODY_BYTES = MAX_BODY * 4          # UTF-8: at most 4 bytes per character

STATUS = {"BAD_FORMAT": 400, "UNKNOWN_TYPE": 400, "UNAUTHORIZED": 401, "TOO_LARGE": 413}

def _int(value, name):
    if not (value.isascii() and value.isdigit()):
        raise ProtocolError("BAD_FORMAT", f"{name} must be a non-negative integer")
    return int(value)

def parse_command(line: str):
    """One command line -> ('hello', env) | ('send', (id, to, nbytes)) | ('ping'|'pong'|'quit', None)."""
    p = line.split()
    if not p:
        raise ProtocolError("BAD_FORMAT", "empty command")
    verb = p[0].upper()
    if verb in ("PING", "PONG", "QUIT"):
        return verb.lower(), None
    if verb == "LOGIN":                                   # LOGIN user last_seq [token]
        if len(p) not in (3, 4):
            raise ProtocolError("BAD_FORMAT", "LOGIN <user> <last_seq> [token]")
        if not USER_RE.match(p[1]):
            raise ProtocolError("BAD_FORMAT", "invalid user name")
        env = {"v": 1, "type": "hello", "from": p[1], "last_seq": _int(p[2], "last_seq")}
        if len(p) == 4:
            if len(p[3]) > MAX_TOKEN:
                raise ProtocolError("BAD_FORMAT", "token too long")
            env["token"] = p[3]
        return "hello", env
    if verb == "SEND":                                    # SEND id to len
        if len(p) != 4:
            raise ProtocolError("BAD_FORMAT", "SEND <id> <to> <len>")
        if not ID_RE.match(p[1]):
            raise ProtocolError("BAD_FORMAT", "invalid id")
        if not TO_RE.match(p[2]):
            raise ProtocolError("BAD_FORMAT", "invalid recipient")
        n = _int(p[3], "len")
        if n == 0:
            raise ProtocolError("BAD_FORMAT", "empty body")
        if n > MAX_BODY_BYTES:
            raise ProtocolError("TOO_LARGE", "body too large")
        return "send", (p[1], p[2], n)
    raise ProtocolError("UNKNOWN_TYPE", verb[:20])

def build_msg(mid, to, sender, body_bytes: bytes) -> dict:
    """The body bytes of a SEND -> canonical msg envelope."""
    try:
        body = body_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise ProtocolError("BAD_FORMAT", "body is not UTF-8")
    if len(body) > MAX_BODY:
        raise ProtocolError("TOO_LARGE", "body too large")
    return {"v": 1, "type": "msg", "id": mid, "from": sender, "to": to,
            "seq": None, "ts": int(time.time()), "body": body}

def _word(value) -> str:
    s = str(value)
    if not s or any(c.isspace() for c in s):
        raise ValueError(f"whitespace not allowed in header field {s!r}")
    return s

def encode(env: dict) -> bytes:
    """Canonical envelope -> bytes for the wire. Raises ValueError if it cannot be expressed."""
    t = env.get("type")
    try:
        if t == "msg":
            body = env["body"].encode("utf-8")
            head = (f"* MSG {_word(env['id'])} {_word(env['from'])} {_word(env['to'])} "
                    f"{int(env.get('seq') or 0)} {int(env.get('ts') or 0)} {len(body)}\r\n")
            return head.encode() + body + b"\r\n"
        if t == "ack":
            return f"200 ACK {_word(env['id'])} {int(env['seq'])}\r\n".encode()
        if t == "sync":
            return f"* SYNC {int(env['up_to'])}\r\n".encode()
        if t in ("ping", "pong"):
            return f"* {t.upper()}\r\n".encode()
        if t == "error":
            detail = " ".join(str(env.get("detail", "")).split())
            code = env.get("code", "BAD_FORMAT")
            return f"{STATUS.get(code, 400)} ERR {code} {detail}\r\n".encode()
    except KeyError as e:
        raise ValueError(f"missing field {e} for type {t!r}")
    raise ValueError(f"cannot encode type {t!r}")
