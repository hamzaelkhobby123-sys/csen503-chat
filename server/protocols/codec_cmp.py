"""CMP (Compact Message Protocol) codec: Protocol 1, carried over WebSocket.

Translates between CMP text frames and the canonical envelope dict defined in
docs/CONTRACT.md, so the core (server/core/router.py) never sees CMP.
Pure functions, no I/O, easy to unit test.

decode() raises ProtocolError(code, detail) for malformed frames. The codes are
the string codes of the contract (BAD_FORMAT, UNKNOWN_TYPE, TOO_LARGE).
This module checks the *syntax* of a frame. The core still checks the
meaning (sender matches hello, empty body, and so on).
"""
import re

VERSION = 1
MAX_BODY = 4000          # characters, same limit as the core
MAX_FRAME = 5000         # reject absurdly large frames before parsing

MAX_TOKEN = 512          # characters; tokens are URL-safe, so they never contain '|'

# Same rule as D's accounts (server/storage/sqlite_store.py USERNAME_RE).
USER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
TO_RE = re.compile(r"^([A-Za-z0-9_.-]{1,32}|group:\d+)$")
ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class ProtocolError(Exception):
    """A malformed frame. The adapter turns it into an error envelope."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _int(value: str, name: str) -> int:
    if not (value.isascii() and value.isdigit()):
        raise ProtocolError("BAD_FORMAT", f"{name} must be a non-negative integer")
    return int(value)


def decode(frame: str) -> dict:
    """CMP frame (str) -> canonical envelope dict."""
    if not isinstance(frame, str) or not frame:
        raise ProtocolError("BAD_FORMAT", "empty frame")
    if len(frame) > MAX_FRAME:
        raise ProtocolError("TOO_LARGE", "frame too large")

    verb = frame.split("|", 1)[0]

    if verb in ("PING", "PONG"):
        return {"v": VERSION, "type": verb.lower()}

    if verb == "HELLO":                       # HELLO|1|user|last_seq[|token]
        p = frame.split("|")
        if len(p) not in (4, 5):              # token is optional (may also be empty)
            raise ProtocolError("BAD_FORMAT", "HELLO needs 4 or 5 fields")
        if _int(p[1], "version") != VERSION:
            raise ProtocolError("BAD_FORMAT", "unsupported version")
        if not USER_RE.match(p[2]):
            raise ProtocolError("BAD_FORMAT", "invalid user name")
        env = {"v": VERSION, "type": "hello", "from": p[2],
               "last_seq": _int(p[3], "last_seq")}
        if len(p) == 5:                       # the core validates the token itself
            if len(p[4]) > MAX_TOKEN:
                raise ProtocolError("BAD_FORMAT", "token too long")
            env["token"] = p[4]
        return env

    if verb == "MSG":                         # MSG|id|from|to|seq|ts|body
        p = frame.split("|", 6)               # body is last, it may contain '|'
        if len(p) != 7:
            raise ProtocolError("BAD_FORMAT", "MSG needs 7 fields")
        if not ID_RE.match(p[1]):
            raise ProtocolError("BAD_FORMAT", "invalid id")
        if not USER_RE.match(p[2]):
            raise ProtocolError("BAD_FORMAT", "invalid sender")
        if not TO_RE.match(p[3]):
            raise ProtocolError("BAD_FORMAT", "invalid recipient")
        if len(p[6]) > MAX_BODY:
            raise ProtocolError("TOO_LARGE", "body too large")
        return {"v": VERSION, "type": "msg", "id": p[1], "from": p[2],
                "to": p[3], "seq": _int(p[4], "seq") or None,
                "ts": _int(p[5], "ts"), "body": p[6]}

    if verb == "ACK":                         # ACK|id|seq
        p = frame.split("|")
        if len(p) != 3:
            raise ProtocolError("BAD_FORMAT", "ACK needs 3 fields")
        return {"v": VERSION, "type": "ack", "id": p[1], "seq": _int(p[2], "seq")}

    if verb == "SYNC":                        # SYNC|up_to
        p = frame.split("|")
        if len(p) != 2:
            raise ProtocolError("BAD_FORMAT", "SYNC needs 2 fields")
        return {"v": VERSION, "type": "sync", "up_to": _int(p[1], "up_to")}

    if verb == "ERR":                         # ERR|code|detail
        p = frame.split("|", 2)               # detail is last, it may contain '|'
        if len(p) != 3:
            raise ProtocolError("BAD_FORMAT", "ERR needs 3 fields")
        return {"v": VERSION, "type": "error", "code": p[1], "detail": p[2]}

    raise ProtocolError("UNKNOWN_TYPE", verb[:20])


def _field(value) -> str:
    """A header field must never contain '|', or the frame becomes ambiguous."""
    s = str(value)
    if "|" in s:
        raise ValueError(f"'|' not allowed in header field {s!r}")
    return s


def encode(env: dict) -> str:
    """Canonical envelope dict -> CMP frame (str). Raises ValueError if the
    envelope cannot be expressed in CMP."""
    t = env.get("type")
    try:
        if t in ("ping", "pong"):
            return t.upper()
        if t == "hello":
            frame = f"HELLO|{VERSION}|{_field(env['from'])}|{int(env.get('last_seq', 0))}"
            if "token" in env:
                frame += f"|{_field(env['token'])}"
            return frame
        if t == "msg":
            return (f"MSG|{_field(env['id'])}|{_field(env['from'])}|{_field(env['to'])}|"
                    f"{int(env.get('seq') or 0)}|{int(env.get('ts') or 0)}|{env['body']}")
        if t == "ack":
            return f"ACK|{_field(env['id'])}|{int(env['seq'])}"
        if t == "sync":
            return f"SYNC|{int(env['up_to'])}"
        if t == "error":
            return f"ERR|{_field(env['code'])}|{env.get('detail', '')}"
    except KeyError as e:
        raise ValueError(f"missing field {e} for type {t!r}")
    raise ValueError(f"cannot encode type {t!r}")
