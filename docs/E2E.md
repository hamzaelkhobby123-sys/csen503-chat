# Additional feature: symmetric end-to-end encryption

## What it does
- Any one-to-one chat or group chat can be switched to encrypted with the 🔓 Encrypt button.
- Each phone encrypts the message body before it is sent and decrypts it after it arrives.
- The server stores and relays only ciphertext (`enc2:...`). It can still route, ack,
  deduplicate and replay messages, because `id`, `from`, `to` and `seq` stay in the clear.
- Works with every protocol (JSON over WebSocket, HTTP+SSE, CMP, TCP-CMD), because only the
  body changes. Offline replay, history across devices and groups work unchanged.

## How it works (code: `client/e2e.js`, used by `client/app.js`)
- **Key sharing (main design decision): a pre-shared passphrase.** Everyone in the chat
  agrees on a passphrase in person and types it on their own phone. It never goes
  to the server in any form, so the server cannot derive the key.
- **Key derivation:** PBKDF2-HMAC-SHA512 (RFC 8018), 20,000 rounds, salt
  `"c503-e2e|" + conversation`, where the conversation is the sorted user pair
  (`alice|bob`) or the group id (`group:12`). Output: a 256-bit key.
  - The salt includes the conversation, so the same passphrase gives a different key in
    every chat.
  - `bench/test_e2e.py` checks our PBKDF2 output byte-for-byte against Python's `hashlib`.
- **Cipher:** XSalsa20-Poly1305 (`nacl.secretbox`) from TweetNaCl (`client/nacl-fast.min.js`),
  a standard authenticated cipher from a library, not a homemade one.
  - Each message uses a new random 24-byte nonce.
  - Wire body: `"enc2:" + base64(nonce ‖ ciphertext ‖ 16-byte tag)`.
  - The Poly1305 tag means a wrong key or a changed byte fails to open; it never shows garbage.
- **Why TweetNaCl and not the browser's `crypto.subtle`:** phones open the app over plain
  `http://<laptop-ip>`, which is not a secure context, and browsers hide `crypto.subtle` there.
  TweetNaCl is pure JavaScript, so it works on every phone.
- **Key check:** after turning encryption on, the panel shows a short code
  (for example `c176 6081`). It is a hash of the key, so it reveals nothing about the key.
  Matching codes on both phones prove both typed the same passphrase.
- **Server side:** `LOG_MESSAGES=1` (set by `scripts/start_demo.ps1`) prints every stored
  message, for example:
  `MSG #421 alice -> bob [ws-json] ENCRYPTED, 141 chars: 'enc2:LBV9jKLmvEwsEs...'`
  The same chat with encryption off shows the readable text, which makes the difference visible.

## Known limits
- The passphrase is shared out of band. There is no automatic key exchange (such as
  Diffie-Hellman), so a weak or reused passphrase weakens the encryption.
- Metadata is not hidden: the server still sees who talks to whom, when, and the message length.
- The passphrase is kept in the tab's `sessionStorage`. After the tab or browser is closed it
  must be typed again, and anyone with access to the unlocked phone can read the chat.
- No forward secrecy: one key per chat, so a leaked passphrase opens all past messages of
  that chat. Changing the passphrase makes older messages unreadable on that phone.
- The terminal clients (CMP test client, TCP-CMD) show the `enc2:...` text and cannot decrypt it.
- Removing someone from a group does not change the key; the group must agree on a new passphrase.
- Encrypted bodies are longer (base64 plus 40 bytes), so the longest encrypted message is
  about 2,950 bytes of UTF-8 text, versus 4,000 characters for plain messages.

## Demo (matches the rubric checks)
1. Run `.\scripts\start_demo.ps1` and keep its terminal visible.
2. Phones A and B open their chat, tap 🔓 Encrypt, and type the same passphrase. Show that
   the key check codes match.
3. Send a message. The phones show the text; the server terminal shows
   `ENCRYPTED ... 'enc2:...'`. For contrast, send one with encryption off: the terminal shows the plain text.
4. Explain the key path: the passphrase is agreed in person, PBKDF2 runs on each phone, and
   nothing about the key is ever sent to the server.
5. Name the algorithms: XSalsa20-Poly1305 (TweetNaCl secretbox) and PBKDF2-HMAC-SHA512.
6. Optional: type a wrong passphrase on B. It shows "Cannot decrypt (wrong passphrase)".

## Comparison: encrypted vs unencrypted
See `docs/RESULTS.md`, "Encrypted vs unencrypted". Measured with `client/e2e-bench.html`
(open it on a phone to measure the phone's crypto cost).
