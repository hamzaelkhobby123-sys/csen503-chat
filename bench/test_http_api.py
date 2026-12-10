"""Smoke-test HTTP endpoints using FastAPI's in-process TestClient."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient
from server.main import app

client = TestClient(app)
username = 'api_smoke_user'
reg = client.post('/register', json={'username': username, 'password':'correct-horse-9'})
assert reg.status_code == 201, reg.text
login = client.post('/login', json={'username': username, 'password':'correct-horse-9'})
assert login.status_code == 200 and login.json().get('token'), login.text
msg_id = 'http-api-smoke-message'
send = client.post('/send', json={'v':1,'type':'msg','id':msg_id,'from':username,'to':'api_smoke_recipient','body':'smoke'})
assert send.status_code == 200 and send.json()['type'] == 'ack', send.text
sync = client.get('/sync?user=api_smoke_recipient&since=0')
assert sync.status_code == 200 and any(m['id'] == msg_id for m in sync.json()), sync.text
assert client.get('/metrics').status_code == 200
print('PASS: register/login, REST send+ack, sync replay, metrics')
