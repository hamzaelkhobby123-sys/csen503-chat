
const input = document.getElementById("messageInput");
const button = document.getElementById("sendButton");
const chat = document.getElementById("chat");

const socket = new WebSocket("ws://192.168.100.7:8081/ws/json");

socket.onopen = function () {
    chat.innerHTML += "<p>Connected as testuser!</p>";

    socket.send(JSON.stringify({
        v: 1,
        type: "hello",
        from: "testuser",
        last_seq: 0
    }));
};

socket.onmessage = function (event) {
    const message = JSON.parse(event.data);
    console.log("Server sent:", message);

    if (message.type === "ack") {
        chat.innerHTML += "<p>Message accepted!</p>";
    }

    if (message.type === "msg") {
        chat.innerHTML += "<p><b>" + message.from + ":</b> " + message.body + "</p>";
    }

    if (message.type === "error") {
        chat.innerHTML += "<p>Error: " + message.code + "</p>";
    }
};

button.onclick = function () {
    const message = input.value.trim();

    if (message !== "" && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({
            v: 1,
            type: "msg",
            id: "msg-" + Date.now() + "-" + Math.random().toString(36).substring(2),
            from: "testuser",
            to: "mariam",
            body: message
        }));

        input.value = "";
    }
};
