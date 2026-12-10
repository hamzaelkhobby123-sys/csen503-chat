(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);

  const username = $('username');
  const recipient = $('recipient');
  const port = $('port');
  const transport = $('transport');
  const token = $('token');

  // The server now serves this page, so the page's own port is the server port.
  const DEFAULT_PORT = '8082';
  let lastUser = '';
  try { lastUser = localStorage.getItem('c503:lastUser') || ''; } catch {}
  username.value = params.get('user') || lastUser;
  recipient.value = params.get('to') || '';
  port.value = params.get('port') || location.port || DEFAULT_PORT;

  let ws = null;
  let es = null;
  let retry = null;
  let retryDelay = 1000;
  let manual = false;

  // State, loaded per user from localStorage by loadState()
  let histories = {};   // conversation name -> array of messages
  let convs = [];       // conversation names, in the order they were opened
  let unread = {};      // conversation name -> unread count
  let queue = [];       // unsent/unacked envelopes (all conversations)
  let lastSeq = 0;      // server seq is global per user, so one checkpoint
  let latencies = [];
  let pendingStarted = {};
  let ackN = 0;
  let condition = 'NEAR AP';

  // ---- Optional end-to-end encryption (per conversation) ----------------------
  // Both people type the same passphrase. It is stretched into a 32-byte key
  // (iterated SHA-512 from the vendored NaCl library) and every message body is
  // sent as  "enc1:" + base64(nonce + secretbox).  The server only ever stores
  // and relays ciphertext. NaCl is pure JavaScript, so this also works on phones
  // over plain http:// (the browser's built-in crypto.subtle does not).
  const ENC = 'enc1:';
  const MAX_ENC_PLAIN = 2500;          // keeps the encrypted body under 4000 chars
  const keys = {};                     // conversation -> Uint8Array key
  const te = new TextEncoder();
  const td = new TextDecoder();
  const hasNacl = typeof nacl !== 'undefined';

  function b64(u8) {
    let s = '';
    u8.forEach(b => { s += String.fromCharCode(b); });
    return btoa(s);
  }

  function unb64(s) {
    const bin = atob(s);
    const u = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    return u;
  }

  // Same salt on both sides: sorted pair for direct chats, the id for groups.
  function convSalt(c) {
    return c.startsWith('group:') ? c : [user(), c].sort().join('|');
  }

  function deriveKey(pass, c) {
    let h = te.encode('c503|' + convSalt(c) + '|' + pass);
    for (let i = 0; i < 5000; i++) h = nacl.hash(h);
    return h.slice(0, 32);
  }

  function passKey(c) { return 'c503:pass:' + user() + ':' + c; }

  function getKey(c) {
    if (!hasNacl || !c) return null;
    if (keys[c]) return keys[c];
    let pass = null;
    try { pass = sessionStorage.getItem(passKey(c)); } catch {}
    if (!pass) return null;
    keys[c] = deriveKey(pass, c);
    return keys[c];
  }

  function setPass(c, pass) {
    keys[c] = deriveKey(pass, c);
    try { sessionStorage.setItem(passKey(c), pass); } catch {}
  }

  function clearPass(c) {
    delete keys[c];
    try { sessionStorage.removeItem(passKey(c)); } catch {}
  }

  function encryptBody(text, key) {
    const nonce = nacl.randomBytes(24);
    const box = nacl.secretbox(te.encode(text), nonce, key);
    const out = new Uint8Array(24 + box.length);
    out.set(nonce);
    out.set(box, 24);
    return ENC + b64(out);
  }

  function decryptBody(body, key) {
    try {
      const raw = unb64(body.slice(ENC.length));
      const plain = nacl.secretbox.open(raw.slice(24), raw.slice(0, 24), key);
      return plain ? td.decode(plain) : null;
    } catch {
      return null;
    }
  }

  // What the user actually sees for a stored message body.
  function shown(m, c) {
    const b = String(m.body || '');
    if (!b.startsWith(ENC)) return b;
    const k = getKey(c);
    if (!k) return '🔒 Encrypted message (enter the chat passphrase to read it)';
    const p = decryptBody(b, k);
    return p === null ? '🔒 Cannot decrypt (wrong passphrase)' : '🔒 ' + p;
  }

  function user() { return username.value.trim(); }
  function peer() { return recipient.value.trim(); }
  function prefix() { return `c503:${user()}:`; }

  function read(key, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem(key) || 'null');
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

  function loadState() {
    histories = read(prefix() + 'hist', {});
    convs = read(prefix() + 'convs', []);
    queue = read(prefix() + 'queue', []);
    lastSeq = Number(read(prefix() + 'seq', 0)) || 0;
    unread = {};
    addConv(peer());
  }

  function addConv(c) {
    if (c && !convs.includes(c)) convs.push(c);
  }

  // Which conversation does a message belong to?
  // group messages -> the group; direct messages -> the other person.
  function convOf(m) {
    const to = String(m.to || '');
    if (to.startsWith('group:')) return to;
    return m.from === user() ? to : String(m.from || '');
  }

  function api() {
    return `${location.protocol === 'https:' ? 'https:' : 'http:'}//${location.hostname}:${port.value}`;
  }

  function wsurl() {
    return `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.hostname}:${port.value}/ws/json`;
  }

  function setStatus(text) {
    $('status').textContent = text;
    $('authMsg').textContent = $('auth').hidden ? '' : text;
  }

  function persist() {
    save(prefix() + 'hist', histories);
    save(prefix() + 'convs', convs);
    save(prefix() + 'queue', queue);
    save(prefix() + 'seq', lastSeq);
    render();
  }

  function id() {
    return crypto.randomUUID
      ? crypto.randomUUID()
      : `m-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }

  function lastOf(c) {
    const h = histories[c] || [];
    return h.length ? h[h.length - 1] : null;
  }

  function renderConvList() {
    const list = $('convList');
    list.replaceChildren();

    if (!convs.length) {
      const p = document.createElement('p');
      p.className = 'empty';
      p.textContent = 'No conversations yet. Type a name or group:ID in Recipient.';
      list.append(p);
      return;
    }

    convs.forEach(c => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'conv' + (c === peer() ? ' active' : '');
      b.dataset.conv = c;

      const name = document.createElement('span');
      name.className = 'convname';
      name.textContent = c;

      const prev = document.createElement('span');
      prev.className = 'convprev';
      const l = lastOf(c);
      prev.textContent = l ? shown(l, c) : 'No messages yet';

      b.append(name, prev);

      if (unread[c]) {
        const u = document.createElement('span');
        u.className = 'unread';
        u.textContent = String(unread[c]);
        b.append(u);
      }

      b.onclick = () => selectConv(c);
      list.append(b);
    });
  }

  function render() {
    const box = $('messages');
    box.replaceChildren();

    const all = histories[peer()] || [];
    const q = ($('search').value || '').trim().toLowerCase();
    const h = q
      ? all.filter(m => (shown(m, peer()) + ' ' + (m.from || '')).toLowerCase().includes(q))
      : all;

    if (!h.length) {
      const p = document.createElement('p');
      p.className = 'empty';
      p.textContent = q
        ? 'No messages match your search.'
        : (peer()
          ? 'No messages in this conversation yet.'
          : 'Pick or type a recipient to start.');
      box.append(p);
    }

    h.slice()
      .sort((a, b) =>
        (a.seq || 1e15) - (b.seq || 1e15) ||
        (a.localOrder || 0) - (b.localOrder || 0)
      )
      .forEach(m => {
        const d = document.createElement('div');
        d.className = 'bubble' + (m.from === user() ? ' mine' : '');

        const body = document.createElement('div');
        body.textContent = (m.from === user() ? '' : `${m.from || 'unknown'}: `) + shown(m, peer());

        const meta = document.createElement('div');
        meta.className = 'meta';
        meta.textContent =
          `${m.seq ? 'seq ' + m.seq + ' · ' : ''}` +
          `${m.acked ? 'Delivered' : (m.from === user() ? 'Pending' : 'Received')}` +
          `${m.ts ? ' · ' + new Date(Number(m.ts) * 1000).toLocaleTimeString() : ''}`;

        d.append(body, meta);
        box.append(d);
      });

    box.scrollTop = box.scrollHeight;

    renderConvList();

    $('queueBadge').textContent = `Queue: ${queue.length}`;
    $('pending').textContent = queue.length;
    $('ackCount').textContent = ackN;
    $('seq').textContent = lastSeq;

    $('mean').textContent = latencies.length
      ? (latencies.reduce((a, b) => a + b.ms, 0) / latencies.length).toFixed(1) + ' ms'
      : '—';

    const locked = !!getKey(peer());
    $('title').textContent = (peer() || 'Conversation') + (locked ? ' 🔒' : '');
    $('lock').textContent = locked ? '🔒 Encrypted' : '🔓 Encrypt';
    $('conversationInfo').textContent =
      `${user() || '?'} → ${peer() || '?'} · ${transport.value.toUpperCase()}`;
  }

  function selectConv(c) {
    recipient.value = c;
    unread[c] = 0;
    addConv(c);
    persist();
  }

  function merge(m) {
    if (!m || !m.id) return;

    const c = convOf(m);
    if (!c) return;

    addConv(c);
    const h = histories[c] || (histories[c] = []);
    const i = h.findIndex(x => x.id === m.id);

    if (i >= 0) {
      h[i] = { ...h[i], ...m };
    } else {
      h.push({ ...m, localOrder: Date.now() + Math.random() });
      if (m.from !== user() && c !== peer()) {
        unread[c] = (unread[c] || 0) + 1;
      }
    }

    if (Number.isSafeInteger(m.seq)) {
      lastSeq = Math.max(lastSeq, m.seq);
    }

    persist();
  }

  function ack(m) {
    queue = queue.filter(x => x.id !== m.id);

    for (const c of Object.keys(histories)) {
      const hit = histories[c].find(x => x.id === m.id);
      if (hit) {
        hit.acked = true;
        hit.seq = m.seq;
        break;
      }
    }

    const pending = pendingStarted[m.id];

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

    if (!user()) {
      setStatus('Enter a username, then Apply');
      return;
    }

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

      const r = await fetch(api() + '/send', {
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
      es = new EventSource(api() + '/events?user=' + encodeURIComponent(user()) + (token.value ? '&token=' + encodeURIComponent(token.value) : ''));
      es.onopen = () => setStatus('SSE connected');

      es.addEventListener('msg', e => {
        try {
          merge(JSON.parse(e.data));
        } catch {}
      });
      es.onerror = () => setStatus('SSE reconnecting');

      flush();
    }).catch(e => {
      setStatus('REST sync failed: ' + e.message);
      schedule();
    });
  }

  async function syncRest() {
    const r = await fetch(
      api() + '/sync?user=' + encodeURIComponent(user()) + '&since=' + lastSeq,
      {
        headers: token.value
          ? { Authorization: 'Bearer ' + token.value }
          : {}
      }
    );

    if (!r.ok) throw Error('HTTP ' + r.status);

    const arr = await r.json();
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

    // Encrypted chat: encrypt in the browser, the server never sees the text.
    const key = getKey(peer());
    if (key) {
      if (body.length > MAX_ENC_PLAIN) {
        setStatus('Encrypted messages: maximum length is ' + MAX_ENC_PLAIN);
        return;
      }
      body = encryptBody(body, key);
    }

    const env = {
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

  // Typing a new recipient opens (and lists) that conversation.
  recipient.addEventListener('change', () => {
    const c = peer();
    if (c) {
      addConv(c);
      unread[c] = 0;
    }
    persist();
  });

  $('apply').onclick = () => {
    try { localStorage.setItem('c503:lastUser', user()); } catch {}
    loadState();
    connect();
    render();
    updateQr();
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
    const r = await fetch(api() + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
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

  function enterApp() {
    $('auth').hidden = true;
    $('me').textContent = user();
    try {
      localStorage.setItem('c503:lastUser', user());
      sessionStorage.setItem('c503:session', JSON.stringify({ user: user(), token: token.value }));
    } catch {}
    loadState();
    connect();
    render();
    updateQr();
  }

  async function doLogin() {
    if (!user() || !$('password').value) {
      setStatus('Enter a username and password');
      return;
    }
    try {
      const d = await account('/login');
      token.value = d.token;
      enterApp();
      setStatus('Logged in as ' + d.username);
    } catch (e) {
      setStatus(e.message);
    }
  }

  $('login').onclick = doLogin;

  $('register').onclick = async () => {
    if (!user() || !$('password').value) {
      setStatus('Enter a username and password');
      return;
    }
    try {
      await account('/register');
      await doLogin();            // create the account, then log straight in
    } catch (e) {
      setStatus(e.message);
    }
  };

  $('authForm').addEventListener('submit', e => {
    e.preventDefault();
    doLogin();
  });

  $('logout').onclick = () => {
    closeTransport();
    token.value = '';
    $('password').value = '';
    try { sessionStorage.removeItem('c503:session'); } catch {}
    $('auth').hidden = false;
    setStatus('Logged out');
    $('authMsg').textContent = '';
  };

  function openChat() {
    const c = peer();
    if (!c) return;
    addConv(c);
    unread[c] = 0;
    persist();
    $('messageInput').focus();
  }

  $('openChat').onclick = openChat;
  recipient.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); openChat(); }
  });

  $('createGroup').onclick = async () => {
    try {
      const members = $('members').value
        .split(',')
        .map(x => x.trim())
        .filter(Boolean);

      const r = await fetch(api() + '/groups', {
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

      const d = await r.json();

      if (!r.ok) {
        throw Error(d.detail || 'Group creation failed');
      }

      $('groupResult').textContent = `Created ${d.to} · members ${d.members.join(', ')}`;
      selectConv(d.to);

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
    const csv = 'condition,latency_ms\n' +
      latencies.map(x => `${x.condition},${x.ms.toFixed(2)}`).join('\n');

    const a = document.createElement('a');

    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = 'person-c-latency.csv';
    a.click();

    URL.revokeObjectURL(a.href);
  };

  // ---- Extras: search, encryption panel, theme -------------------------------
  $('search').addEventListener('input', render);

  $('lock').onclick = () => { $('cryptoPanel').hidden = !$('cryptoPanel').hidden; };

  function turnOnEncryption() {
    const c = peer();
    const pass = $('pass').value;
    if (!hasNacl) { setStatus('Encryption library not loaded'); return; }
    if (!c) { setStatus('Open a conversation first'); return; }
    if (pass.length < 4) { setStatus('Passphrase: at least 4 characters'); return; }
    setPass(c, pass);
    $('pass').value = '';
    $('cryptoPanel').hidden = true;
    setStatus('Encryption on for ' + c);
    render();
  }

  $('setPass').onclick = turnOnEncryption;
  $('pass').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); turnOnEncryption(); }
  });

  $('clearPass').onclick = () => {
    clearPass(peer());
    $('cryptoPanel').hidden = true;
    setStatus('Encryption off for ' + (peer() || 'this chat'));
    render();
  };

  function applyTheme(t) {
    if (t) document.documentElement.setAttribute('data-theme', t);
    else document.documentElement.removeAttribute('data-theme');
  }

  try { applyTheme(localStorage.getItem('c503:theme')); } catch {}

  $('theme').onclick = () => {
    const cur = document.documentElement.getAttribute('data-theme') ||
      (window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    const next = cur === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    try { localStorage.setItem('c503:theme', next); } catch {}
  };

  // ---- Share on phone: address text + QR code -------------------------
  // The address box is prefilled with this page's own host:port. When the
  // page is opened as localhost, type the laptop's LAN IP (e.g. 192.168.1.5:8082).
  function shareUrl() {
    const host = $('shareHost').value.trim() || location.host;
    return `http://${host}/`;
  }

  function updateQr() {
    const url = shareUrl();
    $('shareUrl').textContent = url;

    const box = $('qr');
    box.replaceChildren();

    if (typeof QRCode === 'undefined') {
      box.textContent = 'QR library not loaded (offline?). Use the address above.';
      return;
    }

    new QRCode(box, { text: url, width: 160, height: 160 });
  }

  $('shareHost').value = location.host || ('127.0.0.1:' + port.value);
  $('shareHost').addEventListener('input', updateQr);

  window.addEventListener('beforeunload', () => {
    manual = true;
    clearTimeout(retry);

    if (ws) ws.close();
    if (es) es.close();
  });

  // Resume a session that is still open in this tab, otherwise show the login screen.
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem('c503:session') || 'null'); } catch {}

  if (saved && saved.user && saved.token) {
    username.value = saved.user;
    token.value = saved.token;
    enterApp();
  } else {
    $('auth').hidden = false;
    loadState();
    render();
    updateQr();
  }
})();
