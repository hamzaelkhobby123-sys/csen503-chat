"""Registry of live connections: user_id -> set of Conn objects."""
import asyncio
import time


class Conn:
    """Wraps a WebSocket so the core never depends on the protocol adapter."""

    def __init__(self, ws):
        self.ws = ws
        self.user_id = None
        self.last_seen = time.time()

    async def send(self, env):
        # Timeout so one slow client cannot stall everyone else.
        await asyncio.wait_for(self.ws.send_json(env), timeout=5)

    async def close(self):
        try:
            await self.ws.close()
        except Exception:
            pass


class ConnectionManager:
    def __init__(self):
        self.by_user = {}

    def add(self, user, conn):
        self.by_user.setdefault(user, set()).add(conn)

    def remove(self, conn):
        if conn.user_id is None:
            return
        conns = self.by_user.get(conn.user_id)
        if conns:
            conns.discard(conn)
            if not conns:
                del self.by_user[conn.user_id]

    def conns_for(self, user):
        return list(self.by_user.get(user, ()))

    def all_conns(self):
        return [c for s in self.by_user.values() for c in s]

    def count(self):
        return sum(len(s) for s in self.by_user.values())