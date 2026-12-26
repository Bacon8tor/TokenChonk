"""Protects permission prompts and taps, using only HMAC-SHA256 so both ends stay small.

Prompts are encrypted (they can hold commands) and signed; taps are signed and numbered, so
nobody on the network can read a command, change what is shown, or fake or replay an "Allow".
"""
import base64
import hashlib
import hmac
import secrets

CHUNK = 240
LIMIT = 2400  # longest prompt the board can hold


def _mac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def subkey(key: str, use: str) -> bytes:
    return _mac(key.encode(), b"clawd " + use.encode())


def _stream(key: bytes, ident: str, part: int, data: bytes) -> bytes:
    pad = b"".join(_mac(key, f"{ident}|{part}|{j}".encode()) for j in range(len(data) // 32 + 1))
    return bytes(a ^ b for a, b in zip(data, pad))


def new_id() -> str:
    return secrets.token_hex(8)


def seal(key: str, ident: str, text: str) -> list[dict]:
    """Messages carrying one prompt. An ident must never be used twice."""
    raw = text.encode("ascii")
    parts = [raw[i:i + CHUNK] for i in range(0, len(raw), CHUNK)] or [b""]
    out = []
    for k, p in enumerate(parts):
        c = _stream(subkey(key, "enc"), ident, k, p)
        mac = _mac(subkey(key, "mac"), f"{ident}|{k}|{len(parts)}|".encode() + c).hex()
        out.append({"t": "ask", "i": ident, "k": k, "of": len(parts), "x": base64.b64encode(c).decode(), "m": mac})
    return out


def event_mac(key: str, nonce: str, seq: int, body: str) -> str:
    return _mac(subkey(key, "ev"), f"{nonce}|{seq}|{body}".encode()).hex()


class Taps:
    """Checks what the board says was tapped during one connection."""

    def __init__(self, key: str):
        self.key, self.nonce, self.seq = key, secrets.token_hex(16), 0

    def check(self, msg: dict) -> str | None:
        seq, body, mac = msg.get("q"), msg.get("b"), msg.get("m")
        if type(seq) is not int or not isinstance(body, str) or not isinstance(mac, str) or seq <= self.seq:
            return None
        if not hmac.compare_digest(mac.encode(), event_mac(self.key, self.nonce, seq, body).encode()):
            return None
        self.seq = seq
        return body
