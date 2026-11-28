"""Contract test for any store.
Usage:
  python bench/test_store_contract.py                                   (tests MemoryStore)
  python bench/test_store_contract.py server.storage.sqlite_store:SqliteStore
The store class must be constructible with no arguments and start empty
(D: default to an in-memory database for this)."""
import importlib, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def load(spec):
    mod, cls = spec.split(":")
    return getattr(importlib.import_module(mod), cls)


spec = sys.argv[1] if len(sys.argv) > 1 else "server.core.store_memory:MemoryStore"
store = load(spec)()


def m(i, frm, to):
    return {"v": 1, "type": "msg", "id": i, "from": frm, "to": to,
            "seq": None, "ts": 1, "body": "x"}


a, new = store.save_message(m("id1", "alice", "bob"))
assert new and a["seq"] >= 1
b, new = store.save_message(m("id2", "alice", "carol"))
assert new and b["seq"] > a["seq"]
dup, new = store.save_message(m("id1", "alice", "bob"))
assert not new and dup["seq"] == a["seq"]
print("PASS: save, increasing seq, duplicate ignored")

assert [x["id"] for x in store.get_messages_since("bob", 0)] == ["id1"]
assert [x["id"] for x in store.get_messages_since("alice", 0)] == ["id1", "id2"]
assert store.get_messages_since("alice", a["seq"])[0]["id"] == "id2"
assert store.get_messages_since("dave", 0) == []
print("PASS: get_messages_since filters by user and seq, ordered by seq")

assert store.resolve_recipients("bob") == ["bob"]
assert store.last_seq() == b["seq"]
print("PASS: resolve_recipients and last_seq")