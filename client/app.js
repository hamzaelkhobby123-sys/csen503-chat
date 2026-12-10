(() => {
'use strict';

const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);

const username = $('username');
const recipient = $('recipient');
const port = $('port');
const transport = $('transport');
const token = $('token');

username.value = params.get('user') || 'mariam';
recipient.value = params.get('to') || 'testuser';
port.value = params.get('port') || '8081';

let ws = null;
let es = null;
let retry = null;
let retryDelay = 1000;
let manual = false;

let lastSeq = 0;
let queue = [];
let history = [];
let latencies = [];
let pendingStarted = {};
let ackN = 0;
let condition = 'NEAR AP';

function user() {
    return username.value.trim();
}

function peer() {
    return recipient.value.trim();
}

function prefix() {
    return `c503:${user()}:`;
}

function histKey() {
    return prefix() + 'history:' + peer();
}

function queueKey() {
    return prefix() + 'queue:' + peer();
}

function seqKey() {
    return prefix() + 'seq:' + peer();
}

try {
    lastSeq = Number(localStorage.getItem(seqKey()) || 0);
} catch {
    lastSeq = 0;
}

function read(key, fallback) {
    try {
        let value = JSON.parse(localStorage.getItem(key) || 'null');
        return value === null ? fallback : value;
    } catch {
        return fallback;
    }
}

function save(key, value) {
    try {
        localStorage.setItem(key, JSON.stringify(value));
    } catch (e) {
        console.warn('Storage unavailable', e);
    }
}

queue = read(queueKey(), []);
history = read(histKey(), []);

function api() {
    return `${location.protocol === 'https:' ? 'https:' : 'http:'}//${location.hostname}:${port.value}`;
}

function wsurl() {
    return `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.hostname}:${port.value}/ws/json`;
}

function setStatus(text) {
    $('status').textContent = text;
}

function persist() {
    save(histKey(), history);
    save(queueKey(), queue);

    try {
        localStorage.setItem(seqKey(), String(lastSeq));
    } catch (e) {
        console.warn('Storage unavailable', e);
    }

    render();
}

function id() {
    return crypto.randomUUID
        ? crypto.randomUUID()
        : `m-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function render() {
    const box = $('messages');
    box.replaceChildren();

    if (!history.length) {
        let p = document.createElement('p');
        p.className = 'empty';
        p.textContent = 'No messages in this local conversation yet.';
        box.append(p);
    }

    history.slice()
        .sort((a, b) =>
            (a.seq || 1e15) - (b.seq || 1e15) ||
            (a.localOrder || 0) - (b.localOrder || 0)
        )
        .forEach(m => {
            let d = document.createElement('div');
            d.className = 'bubble' + (m.from === user() ? ' mine' : '');

            let body = document.createElement('div');
            body.textContent = `${m.from || 'unknown'}: ${m.body || ''}`;

            let meta = document.createElement('div');
            meta.className = 'meta';
            meta.textContent =
                `${m.seq ? 'seq ' + m.seq + ' · ' : ''}` +
                `${m.acked ? 'Delivered' : (m.from === user() ? 'Pending' : 'Received')}` +
                `${m.ts ? ' · ' + new Date(Number(m.ts) * 1000).toLocaleTimeString() : ''}`;

            d.append(body, meta);
            box.append(d);
        });

    box.scrollTop = box.scrollHeight;

    $('queueBadge').textContent = `Queue: ${queue.length}`;
    $('pending').textContent = queue.length;
    $('ackCount').textContent = ackN;
    $('seq').textContent = lastSeq;

    $('mean').textContent = latencies.length
        ? (latencies.reduce((a, b) => a + b.ms, 0) / latencies.length).toFixed(1) + ' ms'
        : '—';

    $('title').textContent = peer();
    $('conversationInfo').textContent =
        `${user()} → ${peer()} · ${transport.value.toUpperCase()}`;
}

function merge(m) {
    if (!m || !m.id) return;

    let i = history.findIndex(x => x.id === m.id);

    if (i >= 0) {
        history[i] = { ...history[i], ...m };
    } else {
        history.push({ ...m, localOrder: Date.now() + Math.random() });
    }

    if (Number.isSafeInteger(m.seq)) {
        lastSeq = Math.max(lastSeq, m.seq);
    }

    persist();
}

function ack(m) {
    queue = queue.filter(x => x.id !== m.id);

    let h = history.find(x => x.id === m.id);

    if (h) {
        h.acked = true;
        h.seq = m.seq;
    }

    let pending = pendingStarted[m.id];

    if (pending) {
        latencies.push({
            condition: pending.condition,
            ms: performance.now() - pending.startedAt
        });

        delete pendingStarted[m.id];
    }

    ackN++;

    if (Number.isSafeInteger(m.seq)) {
        lastSeq = Math.max(lastSeq, m.seq);
    }

    persist();
}

function sendWs(env) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        try {
            ws.send(JSON.stringify(env));
            return true;
        } catch {}
    }

    return false;
}

function closeTransport() {
    manual = true;
    clearTimeout(retry);
    retry = null;

    if (ws) {
        ws.onclose = null;
        ws.close();
        ws = null;
    }

    if (es) {
        es.close();
        es = null;
    }

    manual = false;
}

function connect() {
    closeTransport();

    if (transport.value === 'sse') {
        connectSse();
        return;
    }

    setStatus('Connecting…');

    try {
        ws = new WebSocket(wsurl());
    } catch (e) {
        setStatus('WebSocket URL error');
        schedule();
        return;
    }

    ws.onopen = () => {
        retryDelay = 1000;
        setStatus('Connected · syncing');

        sendWs({
            v: 1,
            type: 'hello',
            from: user(),
            token: token.value || undefined,
            last_seq: lastSeq
        });

        flush();
    };

    ws.onmessage = e => {
        let m;

        try {
            m = JSON.parse(e.data);
        } catch {
            return;
        }

        handle(m);
    };

    ws.onerror = () => setStatus('Connection error');

    ws.onclose = () => {
        if (!manual) {
            setStatus('Disconnected · retrying');
            schedule();
        }
    };
}

function schedule() {
    if (retry || manual) return;

    retry = setTimeout(() => {
        retry = null;
        retryDelay = Math.min(retryDelay * 2, 15000);
        connect();
    }, retryDelay);
}

function handle(m) {
    if (m.type === 'msg') {
        merge(m);
    } else if (m.type === 'ack') {
        ack(m);
    } else if (m.type === 'sync') {
        lastSeq = Math.max(lastSeq, Number(m.up_to) || 0);
        persist();
        setStatus('Connected · synchronized');
        flush();
    } else if (m.type === 'ping') {
        sendWs({ v: 1, type: 'pong' });
    } else if (m.type === 'error') {
        setStatus('Server error: ' + (m.code || 'unknown'));
    }
}

function flush() {
    if (transport.value === 'ws') {
        queue.forEach(m => {
            pendingStarted[m.id] = pendingStarted[m.id] || {
                startedAt: performance.now(),
                condition
            };

            sendWs(m);
        });
    } else {
        queue.forEach(restSend);
    }
}

async function restSend(m) {
    try {
        pendingStarted[m.id] = pendingStarted[m.id] || {
            startedAt: performance.now(),
            condition
        };

        let r = await fetch(api() + '/send', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                ...(token.value ? { Authorization: 'Bearer ' + token.value } : {})
            },
            body: JSON.stringify(m)
        });

        if (!r.ok) throw Error(await r.text());

        const response = await r.json();

        if (!response || typeof response !== 'object') {
            throw Error('Unexpected /send response');
        }

        ack(response);
    } catch (e) {
        setStatus('REST send pending · ' + e.message);
    }
}

function connectSse() {
    setStatus('REST/SSE syncing');

    syncRest().then(() => {
        es = new EventSource(
            api() + '/events?user=' + encodeURIComponent(user())
        );

        es.onopen = () => setStatus('SSE connected');

        es.onmessage = e => {
            try {
                merge(JSON.parse(e.data));
            } catch {}
        };

        es.onerror = () => setStatus('SSE reconnecting');

        flush();
    }).catch(e => {
        setStatus('REST sync failed: ' + e.message);
        schedule();
    });
}

async function syncRest() {
    let r = await fetch(
        api() + '/sync?user=' + encodeURIComponent(user()) + '&since=' + lastSeq,
        {
            headers: token.value
                ? { Authorization: 'Bearer ' + token.value }
                : {}
        }
    );

    if (!r.ok) throw Error('HTTP ' + r.status);

    let arr = await r.json();
    arr.forEach(merge);
    persist();
}

function sendMessage() {
    let body = $('messageInput').value.trim();

    if (!body) return;

    if (!user() || !peer()) {
        setStatus('Enter a username and recipient first');
        return;
    }

    if (body.length > 4000) {
        setStatus('Maximum message length is 4000');
        return;
    }

    let env = {
        v: 1,
        type: 'msg',
        id: id(),
        from: user(),
        to: peer(),
        seq: null,
        ts: Math.floor(Date.now() / 1000),
        body
    };

    queue.push(env);
    merge({ ...env, localOrder: Date.now() });
    persist();

    $('messageInput').value = '';

    pendingStarted[env.id] = {
        startedAt: performance.now(),
        condition
    };

    if (transport.value === 'ws') {
        if (!sendWs(env)) {
            setStatus('Offline · queued for retry');
        }
    } else {
        restSend(env);
    }
}

$('composer').addEventListener('submit', e => {
    e.preventDefault();
    sendMessage();
});

$('messageInput').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
    }
});

$('apply').onclick = () => {
    history = read(histKey(), []);
    queue = read(queueKey(), []);

    try {
        lastSeq = Number(localStorage.getItem(seqKey()) || 0);
    } catch {
        lastSeq = 0;
    }

    connect();
    render();
};

$('sync').onclick = () => {
    if (transport.value === 'ws') {
        sendWs({
            v: 1,
            type: 'hello',
            from: user(),
            token: token.value || undefined,
            last_seq: lastSeq
        });
    } else {
        syncRest()
            .then(() => setStatus('Sync complete'))
            .catch(e => setStatus(e.message));
    }
};

async function account(path) {
    let r = await fetch(api() + path, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            username: user(),
            password: $('password').value
        })
    });

    let d;

    try {
        d = await r.json();
    } catch {
        d = {};
    }

    if (!r.ok) {
        throw Error(d.detail || d.message || 'Request failed (HTTP ' + r.status + ')');
    }

    return d;
}

$('register').onclick = async () => {
    try {
        await account('/register');
        setStatus('Registered; now login');
    } catch (e) {
        setStatus(e.message);
    }
};

$('login').onclick = async () => {
    try {
        let d = await account('/login');

        token.value = d.token;
        setStatus('Logged in as ' + d.username);
        connect();
    } catch (e) {
        setStatus(e.message);
    }
};

$('createGroup').onclick = async () => {
    try {
        let members = $('members').value
            .split(',')
            .map(x => x.trim())
            .filter(Boolean);

        let r = await fetch(api() + '/groups', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                Authorization: 'Bearer ' + token.value
            },
            body: JSON.stringify({
                name: $('groupName').value,
                members
            })
        });

        let d = await r.json();

        if (!r.ok) {
            throw Error(d.detail || 'Group creation failed');
        }

        $('groupResult').textContent =
            `Created group:${d.group_id} · members ${d.members.join(', ')}`;

        recipient.value = 'group:' + d.group_id;
    } catch (e) {
        $('groupResult').textContent = e.message;
    }
};

$('mark').onclick = () => {
    condition = condition === 'NEAR AP' ? 'FAR AP' : 'NEAR AP';

    $('mark').textContent = 'Mark test: ' + condition;
    $('testNote').textContent = 'Current measurement condition: ' + condition;
};

$('csv').onclick = () => {
    let csv = 'condition,latency_ms\n' +
        latencies.map(x => `${x.condition},${x.ms.toFixed(2)}`).join('\n');

    let a = document.createElement('a');

    a.href = URL.createObjectURL(
        new Blob([csv], { type: 'text/csv' })
    );

    a.download = 'person-c-latency.csv';
    a.click();

    URL.revokeObjectURL(a.href);
};

window.addEventListener('beforeunload', () => {
    manual = true;
    clearTimeout(retry);

    if (ws) ws.close();
    if (es) es.close();
});

render();
connect();

})();
