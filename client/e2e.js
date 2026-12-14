// End-to-end encryption for message bodies (additional feature).
//
// Symmetric, pre-shared key: everyone in a conversation types the same
// passphrase on their own phone; it never goes to the server. Each browser
// turns it into the same 256-bit key and encrypts every body before sending:
//
//   key  = PBKDF2-HMAC-SHA512(passphrase, salt = "c503-e2e|" + conversation, 20000 rounds)[0..32)
//   body = "enc2:" + base64( nonce(24 random bytes) || secretbox(plaintext, nonce, key) )
//
// secretbox is XSalsa20-Poly1305 from TweetNaCl (nacl-fast.min.js, a standard,
// audited library). Poly1305 is a MAC, so a tampered or wrong-key message
// fails to open instead of showing garbage. PBKDF2 (RFC 8018) and HMAC
// (RFC 2104) are built on TweetNaCl's SHA-512 because the browser's own
// crypto.subtle is missing on phones over plain http:// (non-secure origin).
// bench/test_e2e.py checks this PBKDF2 against Python's hashlib.
//
// The server only stores and relays the "enc2:..." text (see LOG_MESSAGES).
(function (global) {
  'use strict';

  const PREFIX = 'enc2:';
  const OLD_PREFIX = 'enc1:';          // first version (plain iterated hash), no longer readable
  const ITERATIONS = 20000;            // about 0.3 s in a laptop browser; done once per chat, then cached
  const NONCE = 24;                    // secretbox nonce bytes
  const te = new TextEncoder();
  const td = new TextDecoder();
  const available = typeof nacl !== 'undefined';

  function b64(u8) {
    let s = '';
    for (let i = 0; i < u8.length; i++) s += String.fromCharCode(u8[i]);
    return btoa(s);
  }

  function unb64(s) {
    const bin = atob(s);
    const u = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    return u;
  }

  function concat(a, b) {
    const out = new Uint8Array(a.length + b.length);
    out.set(a);
    out.set(b, a.length);
    return out;
  }

  // HMAC-SHA512 (RFC 2104). SHA-512 block size is 128 bytes.
  function hmacPads(key) {
    if (key.length > 128) key = nacl.hash(key);
    const ipad = new Uint8Array(128).fill(0x36);
    const opad = new Uint8Array(128).fill(0x5c);
    for (let i = 0; i < key.length; i++) { ipad[i] ^= key[i]; opad[i] ^= key[i]; }
    return { ipad, opad };
  }

  function hmac(pads, msg) {
    return nacl.hash(concat(pads.opad, nacl.hash(concat(pads.ipad, msg))));
  }

  // PBKDF2-HMAC-SHA512 (RFC 8018), first 64-byte block only (we need 32 bytes).
  function pbkdf2(password, salt, iterations) {
    const pads = hmacPads(password);
    let u = hmac(pads, concat(salt, new Uint8Array([0, 0, 0, 1])));
    const t = u.slice();
    for (let i = 1; i < iterations; i++) {
      u = hmac(pads, u);
      for (let j = 0; j < t.length; j++) t[j] ^= u[j];
    }
    return t;
  }

  // Same passphrase + same conversation -> same key on every member's phone.
  function deriveKey(passphrase, conversation) {
    const salt = te.encode('c503-e2e|' + conversation);
    return pbkdf2(te.encode(passphrase), salt, ITERATIONS).slice(0, 32);
  }

  // Short code both people can compare aloud to confirm they typed the same
  // passphrase. It is a hash of the key, so it reveals nothing about the key.
  function fingerprint(key) {
    const h = nacl.hash(concat(te.encode('c503-fp|'), key));
    const hex = Array.from(h.slice(0, 4), b => b.toString(16).padStart(2, '0')).join('');
    return hex.slice(0, 4) + ' ' + hex.slice(4);
  }

  function encrypt(text, key) {
    const nonce = nacl.randomBytes(NONCE);          // fresh random nonce per message
    const box = nacl.secretbox(te.encode(text), nonce, key);
    return PREFIX + b64(concat(nonce, box));
  }

  // Returns the plaintext, or null if the key is wrong or the data was changed.
  function decrypt(body, key) {
    try {
      const raw = unb64(body.slice(PREFIX.length));
      const plain = nacl.secretbox.open(raw.slice(NONCE), raw.slice(0, NONCE), key);
      return plain ? td.decode(plain) : null;
    } catch {
      return null;
    }
  }

  // Length the encrypted body will have, so the sender can check the server's
  // 4000-character limit before sending (Arabic text takes 2 bytes a letter).
  function encryptedLength(text) {
    const bytes = te.encode(text).length + NONCE + 16;       // + nonce + Poly1305 tag
    return PREFIX.length + Math.ceil(bytes / 3) * 4;
  }

  const isEncrypted = b => b.startsWith(PREFIX);
  const isOldFormat = b => b.startsWith(OLD_PREFIX);

  global.E2E = {
    available, PREFIX, ITERATIONS,
    pbkdf2, deriveKey, fingerprint, encrypt, decrypt, encryptedLength,
    isEncrypted, isOldFormat,
  };
})(window);
