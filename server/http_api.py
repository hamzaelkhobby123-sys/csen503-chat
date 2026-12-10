"""HTTP companion API: REST send/sync and SSE events.

Accounts, groups, history and metrics live in D's routers (storage/api.py,
metrics/api.py), which are included first in main.py. The duplicate copies that
used to be here were removed because they could never be reached.
"""
import asyncio, json, time
from collections import defaultdict
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from .core.router import store, manager, safe_send, MAX_BODY
from .core.groups import resolve as _resolve

router = APIRouter()
_metrics = defaultdict(int)

class Message(BaseModel):
    v: int = 1
    type: str = "msg"
    id: str
    from_: str = Field(alias='from')
    to: str
    body: str
    ts: int | float | None = None

# The JSON protocol field is literally `from`; Python uses `from_`.

@router.get('/sync')
def sync(user: str, since: int = 0):
    if since < 0: raise HTTPException(400, 'since must be >= 0')
    return store.get_messages_since(user, since)

@router.post('/send')
async def send(data: Message):
    env = {'v': data.v, 'type':'msg', 'id':data.id, 'from':data.from_, 'to':data.to,
           'body':data.body, 'ts':data.ts or int(time.time())}
    if not env['from'] or not env['to'] or not env['id'] or not env['body']:
        raise HTTPException(400, 'id/from/to/body are required')
    if len(env['body']) > MAX_BODY: raise HTTPException(413, 'body exceeds 4000 characters')
    stored, fresh = store.save_message(env)
    _metrics['messages_stored'] += int(fresh)
    ack = {'v':1,'type':'ack','id':stored['id'],'seq':stored['seq']}
    if fresh:
        recipients = set(_resolve(env['to'])) | {env['from']}
        for who in recipients:
            for conn in manager.conns_for(who):
                if conn.user_id != env['from'] or conn is not None:
                    await safe_send(conn, stored)
    return ack

@router.get('/events')
async def events(request: Request, user: str):
    try: cursor = int(request.headers.get('last-event-id','0'))
    except ValueError: cursor = 0
    cursor = max(0,cursor)
    async def stream():
        nonlocal cursor
        yield 'retry: 2000\n\n'
        while not await request.is_disconnected():
            batch = store.get_messages_since(user, cursor)
            for msg in batch:
                seq = int(msg.get('seq',0)); cursor = max(cursor,seq)
                yield f'id: {seq}\nevent: message\ndata: {json.dumps(msg,separators=(",",":"))}\n\n'
            yield f': heartbeat {int(time.time())}\n\n'
            await asyncio.sleep(0.75)
    return StreamingResponse(stream(), media_type='text/event-stream', headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
