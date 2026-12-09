(() => {
"use strict";

const input = document.getElementById("messageInput");
const button = document.getElementById("sendButton");
const chat = document.getElementById("chat");
const status = document.getElementById("status");

const params = new URLSearchParams(window.location.search);
const USER = (params.get("user") || "mariam").trim();
const RECIPIENT = (params.get("to") || "testuser").trim();
const HISTORY_KEY = `chatHistory:${USER}`;
const QUEUE_KEY = `offlineQueue:${USER}`;
const SEQ_KEY = `lastSeq:${USER}`;
const RETRY_INTERVAL = 2500;
const MAX_RECONNECT_DELAY = 15000;
const MAX_LOCAL_HISTORY = 1000;

function makeWebSocketUrl() {
    const host = window.location.hostname || "localhost";
    const pagePort = window.location.port;
    const explicitPort = params.get("wsPort");
    // Common development setup: static client on 8080, API on 8081.
    const port = explicitPort || (pagePort === "8080" ? "8081" : (pagePort || "8000"));
    const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${scheme}//${host}:${port}/ws/json`;
}
const WS_URL = makeWebSocketUrl();

let socket = null;
let reconnectDelay = 1000;
let reconnectTimer = null;
let retryTimer = null;
let manuallyClosed = false;
let history = loadStorage(HISTORY_KEY, []);
let offlineQueue = loadStorage(QUEUE_KEY, []);
let lastSeq = readSequence();

function loadStorage(key, fallback) {
    try {
        const raw = localStorage.getItem(key);
        const parsed = raw ? JSON.parse(raw) : fallback;
        return Array.isArray(fallback) ? (Array.isArray(parsed) ? parsed : fallback) : parsed;
    } catch {
        return fallback;
    }
}
function saveStorage(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); }
    catch (error) { console.warn("Could not persist chat data:", error); }
}
function readSequence() {
    const value = Number(localStorage.getItem(SEQ_KEY) || 0);
    return Number.isSafeInteger(value) && value >= 0 ? value : 0;
}
function persistHistory() { saveStorage(HISTORY_KEY, history); }
function persistQueue() { saveStorage(QUEUE_KEY, offlineQueue); }
function createMessageId() {
    return window.crypto && typeof window.crypto.randomUUID === "function"
        ? window.crypto.randomUUID()
        : `msg-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
function updateSequence(message) {
    if (Number.isSafeInteger(message.seq) && message.seq > 0) {
        lastSeq = Math.max(lastSeq, message.seq);
        try { localStorage.setItem(SEQ_KEY, String(lastSeq)); } catch {}
    }
}
function messageKey(message) { return String(message.id); }
function sortHistory() {
    history.sort((a, b) => {
        const as = Number.isSafeInteger(a.seq) ? a.seq : Number.MAX_SAFE_INTEGER;
        const bs = Number.isSafeInteger(b.seq) ? b.seq : Number.MAX_SAFE_INTEGER;
        if (as !== bs) return as - bs;
        return (a.localOrder || 0) - (b.localOrder || 0);
    });
}
function renderMessage(message) {
    const row = document.createElement("p");
    row.className = "message";
    const sender = document.createElement("strong");
    sender.textContent = `${message.from || "Unknown"}: `;
    const body = document.createElement("span");
    body.textContent = String(message.body || "");
    row.append(sender, body);
    chat.appendChild(row);
}
function renderHistory() {
    chat.replaceChildren();
    sortHistory();
    history.forEach(renderMessage);
    chat.scrollTop = chat.scrollHeight;
}
function addOrUpdateMessage(message) {
    if (!message || typeof message.id !== "string" || typeof message.body !== "string") return;
    const existingIndex = history.findIndex(item => messageKey(item) === messageKey(message));
    if (existingIndex >= 0) {
        history[existingIndex] = { ...history[existingIndex], ...message };
    } else {
        history.push({ ...message, localOrder: Date.now() + Math.random() });
    }
    if (history.length > MAX_LOCAL_HISTORY) history = history.slice(-MAX_LOCAL_HISTORY);
    updateSequence(message);
    sortHistory();
    persistHistory();
    renderHistory();
}
function acknowledge(id, seq) {
    offlineQueue = offlineQueue.filter(message => message.id !== id);
    persistQueue();
    const item = history.find(message => message.id === id);
    if (item && Number.isSafeInteger(seq)) {
        item.seq = seq;
        persistHistory();
        sortHistory();
        renderHistory();
    }
    if (Number.isSafeInteger(seq)) updateSequence({ seq });
}
function safeSend(ws, envelope) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        try { ws.send(JSON.stringify(envelope)); return true; }
        catch (error) { console.warn("Send failed; message remains queued", error); }
    }
    return false;
}
function sendPendingMessages() {
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    offlineQueue.forEach(message => safeSend(socket, message));
}
function startRetryLoop() {
    clearInterval(retryTimer);
    retryTimer = setInterval(sendPendingMessages, RETRY_INTERVAL);
}
function connect() {
    if (manuallyClosed) return;
    status.textContent = `Connecting as ${USER}…`;
    let ws;
    try { ws = new WebSocket(WS_URL); }
    catch (error) {
        status.textContent = "Invalid WebSocket configuration";
        scheduleReconnect();
        return;
    }
    socket = ws;
    ws.onopen = () => {
        if (socket !== ws) return;
        status.textContent = "Connected; synchronizing…";
        reconnectDelay = 1000;
        safeSend(ws, { v: 1, type: "hello", from: USER, last_seq: lastSeq });
    };
    ws.onmessage = event => {
        if (socket !== ws) return;
        let message;
        try { message = JSON.parse(event.data); }
        catch { console.warn("Ignored invalid server JSON"); return; }
        switch (message.type) {
            case "ack":
                acknowledge(message.id, message.seq);
                status.textContent = "Connected";
                break;
            case "msg":
                addOrUpdateMessage(message);
                break;
            case "sync":
                updateSequence({ seq: message.up_to });
                status.textContent = `Connected · ${USER} → ${RECIPIENT}`;
                sendPendingMessages();
                break;
            case "ping":
                safeSend(ws, { v: 1, type: "pong" });
                break;
            case "error":
                status.textContent = `Server error: ${message.code || "unknown"}`;
                console.error("Server error:", message);
                break;
            case "pong":
                break;
            default:
                console.warn("Unknown server frame:", message.type);
        }
    };
    ws.onclose = () => {
        if (socket !== ws) return;
        status.textContent = "Disconnected · reconnecting";
        scheduleReconnect();
    };
    ws.onerror = () => {
        if (socket === ws) status.textContent = "Connection error · retrying";
    };
}
function scheduleReconnect() {
    if (manuallyClosed || reconnectTimer) return;
    const delay = reconnectDelay;
    reconnectDelay = Math.min(reconnectDelay * 2, MAX_RECONNECT_DELAY);
    reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        connect();
    }, delay);
}
function sendMessage() {
    const body = input.value.trim();
    if (!body || body.length > 4000) {
        if (body.length > 4000) status.textContent = "Message too long (maximum 4000 characters)";
        return;
    }
    const message = { v: 1, type: "msg", id: createMessageId(), from: USER, to: RECIPIENT, body };
    addOrUpdateMessage({ ...message, localOrder: Date.now() });
    offlineQueue.push(message);
    persistQueue();
    input.value = "";
    if (!safeSend(socket, message)) status.textContent = "Message queued offline";
}
button.addEventListener("click", sendMessage);
input.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
    }
});
window.addEventListener("beforeunload", () => {
    manuallyClosed = true;
    clearTimeout(reconnectTimer);
    clearInterval(retryTimer);
    if (socket) socket.close();
});
status.textContent = `Starting · ${USER} → ${RECIPIENT}`;
renderHistory();
connect();
startRetryLoop();
})();
