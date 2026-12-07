const input = document.getElementById("messageInput");
const button = document.getElementById("sendButton");
const chat = document.getElementById("chat");
const status = document.getElementById("status");

const USER = "mariam";
const RECIPIENT = "testuser";
const WS_URL = "ws://127.0.0.1:8081/ws/json";

let socket;
let reconnectDelay = 1000;
let reconnectTimer = null;
let manuallyClosed = false;

const MAX_RECONNECT_DELAY = 15000;
const MAX_REMEMBERED_IDS = 500;

function loadStorage(key, fallback) {
    try {
        const value = localStorage.getItem(key);
        return value ? JSON.parse(value) : fallback;
    } catch {
        return fallback;
    }
}

let offlineQueue = loadStorage("offlineQueue", []);
let receivedIds = new Set(loadStorage("receivedIds", []));
let lastSeq = Number(localStorage.getItem("lastSeq") || 0);

function saveQueue() {
    localStorage.setItem("offlineQueue", JSON.stringify(offlineQueue));
}

function showMessage(text, className = "system") {
    const element = document.createElement("p");
    element.className = className;
    element.textContent = text;

    chat.appendChild(element);
    chat.scrollTop = chat.scrollHeight;
}

function rememberReceivedId(id) {
    receivedIds.add(id);

    while (receivedIds.size > MAX_REMEMBERED_IDS) {
        const oldest = receivedIds.values().next().value;
        receivedIds.delete(oldest);
    }

    localStorage.setItem(
        "receivedIds",
        JSON.stringify([...receivedIds])
    );
}

function updateSequence(message) {
    if (Number.isFinite(message.seq)) {
        lastSeq = Math.max(lastSeq, message.seq);
        localStorage.setItem("lastSeq", String(lastSeq));
    }
}

function removeAcknowledgedMessage(id) {
    const previousLength = offlineQueue.length;

    offlineQueue = offlineQueue.filter(message => message.id !== id);

    if (offlineQueue.length !== previousLength) {
        saveQueue();
    }
}

function sendPendingMessages() {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
        return;
    }

    for (const message of offlineQueue) {
        if (socket.readyState !== WebSocket.OPEN) {
            break;
        }

        socket.send(JSON.stringify(message));
    }
}

function connect() {
    if (manuallyClosed) return;

    status.textContent = "Connecting...";

    const ws = new WebSocket(WS_URL);
    socket = ws;

    ws.onopen = function () {
        if (socket !== ws) return;

        status.textContent = "Connected";
        reconnectDelay = 1000;

        ws.send(JSON.stringify({
            v: 1,
            type: "hello",
            from: USER,
            last_seq: lastSeq
        }));

        showMessage("Connected to server");

        // Resend pending messages using their original IDs.
        // The server should deduplicate repeated IDs.
        sendPendingMessages();
    };

    ws.onmessage = function (event) {
        if (socket !== ws) return;

        let message;

        try {
            message = JSON.parse(event.data);
        } catch {
            showMessage("Received invalid server data.");
            return;
        }

        if (message.type === "ack") {
            removeAcknowledgedMessage(message.id);
            showMessage("Message accepted by server");
        }

        if (message.type === "msg") {
            updateSequence(message);

            if (receivedIds.has(message.id)) {
                return;
            }

            rememberReceivedId(message.id);

            showMessage(
                message.from + ": " + message.body,
                "message"
            );
        }

        if (message.type === "sync") {
            if (Array.isArray(message.messages)) {
                message.messages.forEach(function (item) {
                    updateSequence(item);

                    if (receivedIds.has(item.id)) return;

                    rememberReceivedId(item.id);

                    showMessage(
                        item.from + ": " + item.body,
                        "message"
                    );
                });
            }
        }

        if (message.type === "error") {
            showMessage("Server error: " + message.code);
        }

        if (message.type === "ping") {
            if (ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({
                    v: 1,
                    type: "pong"
                }));
            }
        }
    };

    ws.onclose = function () {
        if (socket !== ws) return;

        status.textContent = "Disconnected";

        if (!manuallyClosed) {
            status.textContent = "Disconnected — reconnecting";

            clearTimeout(reconnectTimer);

            const delay = reconnectDelay;
            reconnectDelay = Math.min(
                reconnectDelay * 2,
                MAX_RECONNECT_DELAY
            );

            reconnectTimer = setTimeout(connect, delay);
        }
    };

    ws.onerror = function () {
        if (socket === ws) {
            status.textContent = "Connection error";
        }
    };
}

function sendMessage() {
    const text = input.value.trim();

    if (text === "") return;

    const message = {
        v: 1,
        type: "msg",
        id: crypto.randomUUID(),
        from: USER,
        to: RECIPIENT,
        body: text
    };

    // Store before sending so a connection failure doesn't
    // discard the message before the server acknowledges it.
    offlineQueue.push(message);
    saveQueue();

    showMessage("You: " + text, "message");

    input.value = "";

    if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify(message));
    } else {
        showMessage("Message queued until connection returns.");
    }
}

button.onclick = sendMessage;

input.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
        sendMessage();
    }
});

connect();