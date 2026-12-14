"""Self-test for the client's end-to-end encryption (client/e2e.js).

Runs e2e.js in Node with the same TweetNaCl file the phones load, then checks:
  1. our PBKDF2-HMAC-SHA512 gives exactly the bytes Python's hashlib gives
     (so the key derivation is the standard algorithm, not a homemade one);
  2. encrypt -> decrypt returns the exact text (Arabic, quotes, |, \\, newlines);
  3. two encryptions of the same text differ (random nonce);
  4. a wrong passphrase and a changed ciphertext both fail to open (Poly1305);
  5. encryptedLength() predicts the real ciphertext length.
Needs Node.js on PATH; prints SKIP otherwise.   python bench/test_e2e.py
"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "client"

HARNESS = r"""
const fs = require('fs');
global.window = global;
global.btoa = s => Buffer.from(s, 'binary').toString('base64');
global.atob = s => Buffer.from(s, 'base64').toString('binary');
eval(fs.readFileSync(process.argv.at(-1) + '/nacl-fast.min.js', 'utf8'));
global.nacl = window.nacl || module.exports;
eval(fs.readFileSync(process.argv.at(-1) + '/e2e.js', 'utf8'));
const E = window.E2E, te = new TextEncoder();
const hex = u => Buffer.from(u).toString('hex');
const text = 'مرحبا "quotes" {braces} | pipe \\ backslash \\n \\t\nsecond line';
const key = E.deriveKey('correct horse battery', 'alice|bob');
const wrong = E.deriveKey('wrong passphrase!', 'alice|bob');
const c1 = E.encrypt(text, key), c2 = E.encrypt(text, key);
const raw = Buffer.from(c1.slice(5), 'base64'); raw[30] ^= 1;
const tampered = 'enc2:' + raw.toString('base64');
console.log(JSON.stringify({
  pbkdf2: hex(E.pbkdf2(te.encode('password'), te.encode('salt'), 1000)),
  key: hex(key),
  roundtrip: E.decrypt(c1, key) === text,
  differ: c1 !== c2,
  wrongKey: E.decrypt(c1, wrong),
  tampered: E.decrypt(tampered, key),
  lenOk: E.encryptedLength(text) === c1.length,
  sample: c1.slice(0, 40),
}));
"""


def main():
    node = shutil.which("node")
    if not node:
        print("SKIP test_e2e: Node.js not installed")
        return 0
    r = subprocess.run([node, "-e", HARNESS, "--", str(CLIENT)],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        print("FAIL test_e2e: node error\n" + r.stderr[-800:])
        return 1
    out = json.loads(r.stdout.strip().splitlines()[-1])

    want_pbkdf2 = hashlib.pbkdf2_hmac("sha512", b"password", b"salt", 1000).hex()
    want_key = hashlib.pbkdf2_hmac("sha512", "correct horse battery".encode(),
                                   "c503-e2e|alice|bob".encode(), 20000)[:32].hex()
    checks = {
        "PBKDF2 matches hashlib": out["pbkdf2"] == want_pbkdf2,
        "derived key matches hashlib (20000 rounds)": out["key"] == want_key,
        "decrypt gives the exact text back": out["roundtrip"],
        "same text encrypts differently (random nonce)": out["differ"],
        "wrong passphrase cannot decrypt": out["wrongKey"] is None,
        "changed ciphertext is rejected": out["tampered"] is None,
        "encryptedLength is exact": out["lenOk"],
    }
    for name, ok in checks.items():
        print(("  ok   " if ok else "  FAIL ") + name)
    print("  sample ciphertext:", out["sample"] + "...")
    failed = [n for n, ok in checks.items() if not ok]
    print("PASS test_e2e" if not failed else f"FAIL test_e2e: {len(failed)} check(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
