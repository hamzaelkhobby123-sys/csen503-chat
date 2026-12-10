"""Protocol 3 adapter: TCP-CMD, a command-line protocol over a raw TCP socket (port 9000).

Different from CMP in syntax (commands and numeric replies instead of
pipe-separated frames), framing (lines plus a length-prefixed body, no WebSocket)
and sender (implied by LOGIN). It plugs into the core exactly like the other
adapters: decode to the canonical envelope, call handle_incoming(), and send
whatever the core produces back through TcpConn.send(). See codec_tcp.py.

TCP_CMD_PORT sets the port (default 9000, 0 disables the listener).
"""
import asyncio
import logging
import os
import time

from ..core.conn_manager import Conn
from ..core.router import error, handle_incoming, manager, safe_send
from .codec_cmp import ProtocolError
from .codec_tcp import MAX_LINE, build_msg, encode, parse_command

log = logging.getLogger("tcp_cmd")

DEFAULT_PORT = 9000
LOGIN_TIMEOUT = 10        # seconds a new connection has to send LOGIN
BODY_TIMEOUT = 10         # seconds to receive the body of a SEND that was announced

def tcp_port():
    return int(os.getenv("TCP_CMD_PORT", str(DEFAULT_PORT)))

class TcpConn(Conn):
    """A Conn that writes TCP-CMD replies and pushes to a socket."""

    def __init__(self, writer):
        super().__init__(None)
        self.writer = writer

    async def send(self, env):
        try:
            data = encode(env)
        except ValueError as e:
            log.warning("cannot encode for TCP-CMD, dropped: %s", e)   # never kill the socket for this
            return
        self.writer.write(data)
        await asyncio.wait_for(self.writer.drain(), timeout=5)         # one slow client cannot stall others

    async def close(self):
        try:
            self.writer.close()
            await self.writer.wait_closed()
        except Exception:
            pass

async def handle_client(reader, writer):
    conn = TcpConn(writer)
    login_deadline = time.time() + LOGIN_TIMEOUT
    try:
        while True:
            wait = None if conn.user_id else max(0.1, login_deadline - time.time())
            try:
                raw = await asyncio.wait_for(reader.readline(), wait)
            except asyncio.TimeoutError:                  # no LOGIN in time: hang up
                break
            except ValueError:                            # line longer than the stream limit
                await safe_send(conn, error("TOO_LARGE", "line too long"))
                break
            if not raw:
                break                                     # client closed
            conn.last_seen = time.time()
            try:
                line = raw.decode("utf-8").rstrip("\r\n")
                verb, arg = parse_command(line)
            except UnicodeDecodeError:
                await safe_send(conn, error("BAD_FORMAT", "line is not UTF-8"))
                continue
            except ProtocolError as e:                    # malformed command: reply, keep going
                await safe_send(conn, error(e.code, e.detail))
                if e.code == "TOO_LARGE" and line.upper().startswith("SEND"):
                    break                                 # cannot skip an unknown amount of body bytes
                continue
            if verb == "quit":
                break
            if verb == "send":
                mid, to, n = arg
                try:
                    data = await asyncio.wait_for(reader.readexactly(n + 2), BODY_TIMEOUT)
                except (asyncio.TimeoutError, asyncio.IncompleteReadError):
                    break                                 # body never arrived
                if data[-2:] != b"\r\n":
                    await safe_send(conn, error("BAD_FORMAT", "body must be followed by CRLF"))
                    break                                 # lost framing: cannot resynchronise
                try:
                    env = build_msg(mid, to, conn.user_id or "", data[:-2])
                except ProtocolError as e:
                    await safe_send(conn, error(e.code, e.detail))
                    continue
            elif verb == "hello":
                env = arg
            else:                                         # ping / pong
                env = {"v": 1, "type": verb}
            await handle_incoming(env, conn)
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    except Exception as e:
        log.warning("tcp connection error: %s", e)
    finally:
        manager.remove(conn)                              # ALWAYS clean the registry
        await conn.close()

async def start_tcp_cmd():
    """Start the listener; returns the asyncio server, or None if disabled or the port is busy."""
    port = tcp_port()
    if port == 0:
        return None
    try:
        server = await asyncio.start_server(handle_client, "0.0.0.0", port, limit=MAX_LINE * 2)
    except OSError as e:                                  # port busy: the rest of the server must still start
        log.warning("TCP-CMD disabled, cannot listen on %s: %s", port, e)
        return None
    log.info("TCP-CMD listening on %s", port)
    return server
