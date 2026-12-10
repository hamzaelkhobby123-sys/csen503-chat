(() => {
"use strict";
const input = document.getElementById("messageInput");
const button = document.getElementById("sendButton");
const chat = document.getElementById("chat");
const status = document.getElementById("status");
const params = new URLSearchParams(location.search);
const USER = params.get("user") || "testuser";
const RECIPIENT = params.get("to") || "mariam";
const host = location.hostname || "localhost";
const port = params.get("wsPort") || (location.port === "8080" ? "8081" : (location.port || "8000"));
const scheme = location.protocol === "https:" ? "wss:" : "ws:";
const socket = new WebSocket(`${scheme}//${host}:${port}/ws/json`);

function append(text, className = "") {
    const p = document.createElement("p");
    p.textContent = text;
    if (className) p.className = className;
    chat.appendChild(p);
    chat.scrollTop = chat.scrollHeight;
}
function send(envelope) {
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(envelope));
}
socket.onopen = () => {
    status.textContent = `Connected as ${USER}`;
    send({ v: 1, type: "hello", from: USER, last_seq: 0 });
};
socket.onmessage = event => {
    let message;
    try { message = JSON.parse(event.data); }
    catch { append("Received invalid server data"); return; }
    if (message.type === "msg") append(`${message.from}: ${message.body}`);
    else if (message.type === "ack") append(`Message accepted (seq ${message.seq})`, "system");
    else if (message.type === "sync") status.textContent = `Connected · synchronized`;
    else if (message.type === "ping") send({ v: 1, type: "pong" });
    else if (message.type === "error") append(`Server error: ${message.code}`);
};
socket.onclose = () => { status.textContent = "Disconnected"; };
socket.onerror = () => { status.textContent = "Connection error"; };
function sendMessage() {
    const body = input.value.trim();
    if (!body) return;
    if (body.length > 4000) { append("Message exceeds 4000 characters"); return; }
    if (socket.readyState !== WebSocket.OPEN) { append("Not connected; message was not sent"); return; }
    send({ v: 1, type: "msg", id: crypto.randomUUID ? crypto.randomUUID() : `msg-${Date.now()}-${Math.random()}`, from: USER, to: RECIPIENT, body });
    input.value = "";
}
button.addEventListener("click", sendMessage);
input.addEventListener("keydown", e => { if (e.key === "Enter") sendMessage(); });
})();
