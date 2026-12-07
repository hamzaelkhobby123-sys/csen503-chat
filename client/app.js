
const input = document.getElementById("messageInput");
const button = document.getElementById("sendButton");
const chat = document.getElementById("chat");
const status = document.getElementById("status");

const USER = "mariam";
const RECIPIENT = "testuser";
const WS_URL = "ws://192.168.100.7:8081/ws/json";

const HISTORY_KEY = "chatHistory";
const QUEUE_KEY = "offlineQueue";
const SEQ_KEY = "lastSeq";

let socket;
let reconnectDelay = 1000;
let reconnectTimer = null;
let manuallyClosed = false;

const MAX_RECONNECT_DELAY = 15000;

// Safely load data from localStorage.
function loadStorage(key, fallback) {
    try {
        const value = localStorage.getItem(key);
        return value ? JSON.parse(value) : fallback;
    } catch {
        return fallback;
    }
}

// Safely save data to localStorage.
function saveStorage(key, value) {
    try {
        localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
        console.error("Storage error:", error);
    }
}

// Generate unique IDs.
function createMessageId() {
    if (window.crypto && crypto.randomUUID) {
        return crypto.randomUUID();
    }

    return "msg-" + Date.now() + "-" +
        Math.random().toString(36).substring(2);
}

let history = loadStorage(HISTORY_KEY, []);
let offlineQueue = loadStorage(QUEUE_KEY, []);
let lastSeq = Number(localStorage.getItem(SEQ_KEY) || 0);

// Render one message safely.
function renderMessage(message) {
    const paragraph = document.createElement("p");
    paragraph.className = "message";
    paragraph.textContent = message.from + ": " + message.body;
    chat.appendChild(paragraph);
}

// Render all locally saved messages after refresh.
function renderSavedHistory() {
    chat.innerHTML = "";

    history.forEach(renderMessage);

    chat.scrollTop = chat.scrollHeight;
}

// Persist chat history.
function saveHistory() {
    saveStorage(HISTORY_KEY, history);
}

// Persist offline queue.
function saveQueue() {
    saveStorage(QUEUE_KEY, offlineQueue);
}

// Store and display a message only if it is new.
function addMessage(message) {
    if (!message || !message.id) return;

    const alreadyExists = history.some(
        item => item.id === message.id
    );

    if (alreadyExists) {
        updateSequence(message);
        return;
    }

    history.push(message);
    saveHistory();

    renderMessage(message);

    chat.scrollTop = chat.scrollHeight;

    updateSequence(message);
}

// Update last received sequence number.
function updateSequence(message) {
    if (Number.isFinite(message.seq)) {
        lastSeq = Math.max(lastSeq, message.seq);

        localStorage.setItem(SEQ_KEY, String(lastSeq));
    }
}

// Remove acknowledged messages from offline queue.
function removeAcknowledgedMessage(id) {
    offlineQueue = offlineQueue.filter(
        message => message.id !== id
    );

    saveQueue();
}

// Send queued messages after reconnect.
function sendPendingMessages() {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
        return;
    }

    offlineQueue.forEach(message => {
        socket.send(JSON.stringify(message));
    });
}

// Connect to server.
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

        sendPendingMessages();
    };

    ws.onmessage = function (event) {
        if (socket !== ws) return;

        let message;

        try {
            message = JSON.parse(event.data);
        } catch {
            console.error("Invalid server response");
            return;
        }

        // Server accepted our message.
        if (message.type === "ack") {
            removeAcknowledgedMessage(message.id);
        }

        // Server delivered or replayed a message.
        if (message.type === "msg") {
            addMessage(message);
        }

        // Server completed history synchronization.
        if (message.type === "sync") {
            status.textContent = "Connected - history synced";
        }

        if (message.type === "error") {
            console.error("Server error:", message.code);
        }

        if (message.type === "ping") {
            ws.send(JSON.stringify({
                v: 1,
                type: "pong"
            }));
        }
    };

    ws.onclose = function () {
        if (socket !== ws) return;

        status.textContent = "Disconnected - reconnecting";

        if (!manuallyClosed) {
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

// Send a new message.
function sendMessage() {
    const text = input.value.trim();

    if (!text) return;

    const message = {
        v: 1,
        type: "msg",
        id: createMessageId(),
        from: USER,
        to: RECIPIENT,
        body: text
    };

    // Save locally immediately.
    addMessage(message);

    // Queue until acknowledged.
    offlineQueue.push(message);
    saveQueue();

    input.value = "";

    // Send if connected.
    if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify(message));
    } else {
        status.textContent = "Message queued offline";
    }
}

// Button click.
button.onclick = sendMessage;

// Enter key.
input.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
        sendMessage();
    }
});

// Display previously saved messages immediately.
renderSavedHistory();

// Connect to server.
connect();
