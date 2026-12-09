"""Unit tests for the CMP codec. Run from the repo root:
    python tests/test_codec_cmp.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server.protocols.codec_cmp import ProtocolError, decode, encode

MID = "3f2b9c1e-aaaa-bbbb-cccc-1234567890ab"


def raises(code, frame):
    try:
        decode(frame)
    except ProtocolError as e:
        assert e.code == code, (e.code, e.detail)
        return
    raise AssertionError(f"expected {code} for {frame!r}")


def test_roundtrip_msg_with_pipes_and_newlines():
    env = {"v": 1, "type": "msg", "id": MID, "from": "alice", "to": "bob",
           "seq": 17, "ts": 1731500000, "body": "a | b |\nc"}
    assert decode(encode(env)) == env


def test_client_msg_seq_zero_becomes_none():
    env = decode(f"MSG|{MID}|alice|group:12|0|1731500000|hi")
    assert env["seq"] is None and env["to"] == "group:12"


def test_roundtrip_other_types():
    for env in [
        {"v": 1, "type": "hello", "from": "alice", "last_seq": 5},
        {"v": 1, "type": "ack", "id": MID, "seq": 9},
        {"v": 1, "type": "sync", "up_to": 9},
        {"v": 1, "type": "error", "code": "BAD_FORMAT", "detail": "bad | thing"},
        {"v": 1, "type": "ping"},
        {"v": 1, "type": "pong"},
    ]:
        assert decode(encode(env)) == env


def test_malformed_frames():
    raises("BAD_FORMAT", "")
    raises("UNKNOWN_TYPE", "NOPE|x")
    raises("BAD_FORMAT", "MSG|too|few")
    raises("BAD_FORMAT", f"MSG|{MID}|bad name|bob|0|1731500000|hi")   # bad sender
    raises("BAD_FORMAT", f"MSG|{MID}|alice|bob|x|1731500000|hi")      # seq not int
    raises("BAD_FORMAT", f"MSG|{MID}|alice|bob|-1|1731500000|hi")     # negative
    raises("BAD_FORMAT", "MSG|short|alice|bob|0|1|hi")                # bad id
    raises("BAD_FORMAT", "HELLO|2|alice|0")                           # bad version
    raises("BAD_FORMAT", "HELLO|1|alice")                             # missing field
    raises("TOO_LARGE", f"MSG|{MID}|alice|bob|0|1731500000|" + "x" * 4001)


def test_encode_rejects_pipe_in_header_field():
    try:
        encode({"v": 1, "type": "msg", "id": MID, "from": "a|b", "to": "bob",
                "seq": 1, "ts": 1, "body": "hi"})
    except ValueError:
        return
    raise AssertionError("expected ValueError")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
