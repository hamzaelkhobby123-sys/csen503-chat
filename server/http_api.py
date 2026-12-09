"""HTTP companion API: REST send/sync/history, SSE events, basic accounts/groups and metrics."""
import asyncio, hashlib, hmac, json, secrets, time
from collections import defaultdict
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ConfigDict
from .core.router import store, manager, safe_send, MAX_BODY
from .core.groups import groups as _groups, resolve as _resolve

router = APIRouter()
_users = {}       # username -> salt:hash (development process-local account registry)
_tokens = {}      # bearer token -> username
_metrics = defaultdict(int)

class Credentials(BaseModel):
    username: str
    password: str

class GroupCreate(BaseModel):
    name: str
    members: list[str] = []

class Message(BaseModel):
    v: int = 1
    type: str = "msg"
    id: str
    from_: str = Field(alias='from')
    to: str
    body: str
    ts: int | float | None = None

# The JSON protocol field is literally `from`; Python uses `from_`.

def _valid_username(name):
    return isinstance(name, str) and 1 <= len(name) <= 32 and name.replace('_','').replace('-','').isalnum()

def _password_record(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 180000)
    return salt.hex()+':'+digest.hex()

def _authenticate(request):
    header = request.headers.get('authorization','')
    token = header[7:] if header.lower().startswith('bearer ') else request.query_params.get('token')
    return _tokens.get(token) if token else None

@router.post('/register', status_code=201)
def register(data: Credentials):
    if not _valid_username(data.username) or len(data.password) < 8:
        raise HTTPException(400, 'username must be 1-32 alphanumeric/_/- and password at least 8 chars')
    if data.username in _users:
        raise HTTPException(409, 'username already exists')
    _users[data.username] = _password_record(data.password)
    _metrics['registrations'] += 1
    return {'username': data.username, 'created': True}

@router.post('/login')
def login(data: Credentials):
    record = _users.get(data.username)
    if not record:
        raise HTTPException(401, 'invalid credentials')
    salt_hex, expected = record.split(':',1)
    actual = _password_record(data.password, bytes.fromhex(salt_hex)).split(':',1)[1]
    if not hmac.compare_digest(expected, actual):
        raise HTTPException(401, 'invalid credentials')
    token = secrets.token_urlsafe(32)
    _tokens[token] = data.username
    _metrics['logins'] += 1
    return {'token': token, 'username': data.username}

@router.post('/groups', status_code=201)
def create_group(data: GroupCreate, request: Request):
    owner = _authenticate(request)
    if not owner: raise HTTPException(401, 'Bearer token required')
    gid = str(max([int(x) for x in _groups.keys()] or [0])+1)
    _groups[gid] = set(data.members) | {owner}
    return {'group_id': gid, 'name': data.name, 'members': sorted(_groups[gid])}

@router.post('/groups/{group_id}/members')
def add_group_member(group_id: str, username: str, request: Request):
    owner = _authenticate(request)
    if not owner: raise HTTPException(401, 'Bearer token required')
    if group_id not in _groups: raise HTTPException(404, 'group not found')
    _groups[group_id].add(username)
    return {'group_id': group_id, 'members': sorted(_groups[group_id])}

@router.get('/sync')
def sync(user: str, since: int = 0):
    if since < 0: raise HTTPException(400, 'since must be >= 0')
    return store.get_messages_since(user, since)

@router.get('/history')
def history(user: str, with_: str = None, since: int = 0):
    # User is supplied explicitly for compatibility with the documented demo API.
    if since < 0: raise HTTPException(400, 'since must be >= 0')
    msgs = store.get_messages_since(user, since)
    if with_:
        msgs = [m for m in msgs if (m.get('from') == with_ or m.get('to') == with_)]
    return msgs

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

@router.get('/metrics')
def metrics():
    return {'active_connections':manager.count(),'last_seq':store.last_seq(),**dict(_metrics),'registered_users':len(_users),'groups':len(_groups)}
