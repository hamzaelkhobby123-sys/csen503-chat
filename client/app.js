let input = document.getElementById("messageInput");
let button = document.getElementById("sendButton");
let chat = document.getElementById("chat");

button.onclick = function() {
    let message = input.value;

    if (message !== "") {
        let paragraph = document.createElement("p");
        paragraph.textContent = message;

        chat.appendChild(paragraph);

        input.value = "";
    }
};