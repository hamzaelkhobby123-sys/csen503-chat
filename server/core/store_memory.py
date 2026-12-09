"""Temporary in-memory store. Same interface D's SQLite store will implement."""


class MemoryStore:
    def __init__(self):
        self.seq = 0            # last assigned global sequence number
        self.messages = []      # stored envelopes, ordered by seq
        self.by_id = {}         # client UUID -> stored envelope (dedup)

    def save_message(self, env):
        """Store a message. Returns (stored_env, is_new).
        A repeated id returns the ORIGINAL stored message with is_new=False."""
        if env["id"] in self.by_id:
            return self.by_id[env["id"]], False
        self.seq += 1
        stored = {**env, "seq": self.seq}
        self.messages.append(stored)
        self.by_id[env["id"]] = stored
        return stored, True

    def get_messages_since(self, user, seq):
        """Everything involving `user` with seq greater than `seq`."""
        from .groups import groups
        memberships = {f"group:{gid}" for gid, members in groups.items() if user in members}
        return [m for m in self.messages
                if m["seq"] > seq and (m["from"] == user or m["to"] == user or m["to"] in memberships)]


    def last_seq(self):
        """Highest seq assigned so far."""
        return self.seq

    def resolve_recipients(self, to):
        """Direct messages only. D's store adds group support."""
        return [to]