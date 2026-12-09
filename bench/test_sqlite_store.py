"""SQLiteStore contract test, including restart persistence."""
import os, tempfile, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server.storage.sqlite_store import SqliteStore as SQLiteStore
fd, path = tempfile.mkstemp(suffix=".sqlite3")
os.close(fd)
try:
    s = SQLiteStore(path)
    m = {"v":1,"type":"msg","id":"a","from":"alice","to":"bob","seq":None,"ts":1,"body":"hi"}
    saved, fresh = s.save_message(m)
    assert fresh and saved["seq"] == 1
    duplicate, fresh = s.save_message(m)
    assert not fresh and duplicate["seq"] == saved["seq"]
    s.close()
    s = SQLiteStore(path)
    assert s.last_seq() == 1
    assert s.get_messages_since("bob", 0)[0]["id"] == "a"
    m2 = {**m, "id":"b", "body":"second"}
    saved2, fresh = s.save_message(m2)
    assert fresh and saved2["seq"] == 2
    assert [x["id"] for x in s.get_messages_since("alice", 1)] == ["b"]
    s.close()
    print("PASS: SQLite contract, idempotency, sequence, restart persistence")
finally:
    try: os.remove(path)
    except OSError: pass
