"""Unit tests for D's SqliteStore beyond the shared contract (no server needed).
Run: python bench/test_storage_d.py"""
import os, sys, tempfile, threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server.storage.sqlite_store import SqliteStore


def m(i, frm, to, body="x"):
    return {"v": 1, "type": "msg", "id": i, "from": frm, "to": to, "seq": None, "ts": 1, "body": body}


s = SqliteStore()

# --- accounts and tokens
assert s.create_user("alice", "pw1234") and s.create_user("bob", "pw1234") and s.create_user("carol", "pw1234")
assert not s.create_user("alice", "other")                       # taken
for bad in ("", "group:1", "a b", "x" * 33):
    try:
        s.create_user(bad, "pw1234"); raise AssertionError(f"accepted username {bad!r}")
    except ValueError:
        pass
assert s.check_password("alice", "pw1234") and not s.check_password("alice", "wrong")
assert not s.check_password("nobody", "pw1234")
row = s.db.execute("SELECT pw_hash FROM users WHERE username='alice'").fetchone()
assert b"pw1234" not in row[0]                                   # never stored in clear
t = s.create_token("alice")
assert s.user_for_token(t) == "alice" and s.user_for_token("forged") is None and s.user_for_token(None) is None
s.delete_token(t)
assert s.user_for_token(t) is None
print("PASS: register, hashed passwords, login tokens, logout")

# --- groups and fan-out
g = s.create_group("team", "alice", ["bob"])
to = g["to"]
assert g["members"] == ["alice", "bob"] and to == f"group:{g['id']}"
assert s.resolve_recipients(to) == ["alice", "bob"]
assert s.resolve_recipients("group:999") == [] and s.resolve_recipients("bob") == ["bob"]
assert s.can_send("alice", to) and not s.can_send("carol", to) and not s.can_send("alice", "group:abc")
gm, _ = s.save_message(m("g1", "alice", to))
assert [x["id"] for x in s.get_messages_since("bob", 0)] == ["g1"]     # bob gets it via the group
assert s.get_messages_since("carol", 0) == []                          # carol is not a member
s.add_member(g["id"], "carol")
assert [x["id"] for x in s.get_messages_since("carol", 0)] == ["g1"]   # new member sees group history
s.remove_member(g["id"], "carol")
assert s.get_messages_since("carol", 0) == []
assert [x["id"] for x in s.get_user_groups("bob")] == [g["id"]]
print("PASS: groups, members, resolve_recipients, group replay")

# --- history per conversation
s.save_message(m("d1", "alice", "bob")); s.save_message(m("d2", "bob", "alice"))
s.save_message(m("d3", "alice", "carol"))
assert [x["id"] for x in s.get_history("alice", "bob")] == ["d1", "d2"]
assert [x["id"] for x in s.get_history("bob", "alice")] == ["d1", "d2"]
assert [x["id"] for x in s.get_history("alice", to)] == ["g1"]
assert [x["id"] for x in s.get_history("alice", "bob", limit=1)] == ["d1"]
first = s.get_history("alice", "bob")[0]["seq"]
assert [x["id"] for x in s.get_history("alice", "bob", since=first)] == ["d2"]
assert [x["id"] for x in s.get_history("alice")] == ["g1", "d1", "d2", "d3"]
print("PASS: history by conversation, since/limit paging")

# --- concurrent retries of the same id: stored exactly once
results = []
def worker():
    results.append(s.save_message(m("race", "alice", "bob")))
ts = [threading.Thread(target=worker) for _ in range(20)]
[x.start() for x in ts]; [x.join() for x in ts]
assert sum(new for _, new in results) == 1 and len({r["seq"] for r, _ in results}) == 1
assert s.db.execute("SELECT COUNT(*) FROM messages WHERE id='race'").fetchone()[0] == 1
print("PASS: 20 concurrent retries of one id -> stored once, same seq")

# --- persistence across a server restart (file DB)
path = os.path.join(tempfile.mkdtemp(), "t.db")
a = SqliteStore(path)
a.create_user("alice", "pw1234"); g2 = a.create_group("g", "alice")
a.save_message(m("p1", "alice", "bob")); a.save_message(m("p2", "alice", g2["to"]))
last = a.last_seq(); a.close()
b = SqliteStore(path)
assert b.last_seq() == last and b.check_password("alice", "pw1234")
assert [x["id"] for x in b.get_messages_since("alice", 0)] == ["p1", "p2"]
n, new = b.save_message(m("p3", "alice", "bob"))
assert new and n["seq"] == last + 1                               # seq keeps increasing after restart
_, new = b.save_message(m("p1", "alice", "bob"))
assert not new                                                     # dedup survives restart too
b.close()
print("PASS: data, seq and dedup survive a restart")
print("ALL D STORAGE TESTS PASSED")
