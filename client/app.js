const input = document.getElementById("messageInput");
const button = document.getElementById("sendButton");
const chat = document.getElementById("chat");

const socket = new WebSocket("ws://127.0.0.1:8081/ws/json");

socket.onopen = function () {
    chat.innerHTML += "<p>Connected to server!</p>";

    socket.send(JSON.stringify({
        v: 1,
        type: "hello",
        from: "mariam",
        last_seq: 0
    }));
};

socket.onmessage = function (event) {
    const message = JSON.parse(event.data);
    console.log("Server sent:", message);

    if (message.type === "ack") {
        chat.innerHTML += "<p>Server received your message!</p>";
    }

    if (message.type === "error") {
        chat.innerHTML += "<p>Error: " + message.code + "</p>";
    }
};

button.onclick = function () {
    console.log("SEND BUTTON CLICKED");
    const message = input.value.trim();

    if (message !== "" && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({
            v: 1,
            type: "msg",
            id: crypto.randomUUID(),
            from: "mariam",
            to: "testuser",
            body: message
        }));

        input.value = "";
    }
};