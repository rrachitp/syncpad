"""Workspace codes and authenticated encryption for everything that leaves the device.

A workspace is shared by sharing its *code* (16 random base32 characters, about 80 bits). The code is
stretched with scrypt into a 256-bit key; every message is sealed with ChaCha20-Poly1305, so peers that
don't know the code can neither read nor forge changes. Discovery broadcasts only a short hash of the
key (the *tag*), which reveals nothing about the code.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import zlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I


class AuthError(Exception):
    """A message could not be decrypted: wrong workspace code or tampered data."""


def new_workspace_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(16))
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def normalize_code(code: str) -> str:
    cleaned = "".join(ch for ch in code.upper() if ch.isalnum())
    if len(cleaned) < 12:
        raise ValueError("workspace codes have 16 characters")
    return cleaned


class Channel:
    def __init__(self, code: str):
        norm = normalize_code(code)
        self.code = "-".join(norm[i:i + 4] for i in range(0, len(norm), 4))
        key = hashlib.scrypt(norm.encode(), salt=b"syncpad/v1", n=2**14, r=8, p=1, dklen=32)
        self._aead = ChaCha20Poly1305(key)
        self.tag = hashlib.sha256(b"tag" + key).hexdigest()[:16]

    def seal(self, obj) -> bytes:
        data = zlib.compress(json.dumps(obj, separators=(",", ":")).encode(), 6)
        nonce = os.urandom(12)
        return nonce + self._aead.encrypt(nonce, data, b"syncpad/v1")

    def open(self, blob: bytes):
        if len(blob) < 28:
            raise AuthError("message too short")
        try:
            data = self._aead.decrypt(blob[:12], blob[12:], b"syncpad/v1")
        except InvalidTag as e:
            raise AuthError("wrong workspace code or corrupted message") from e
        return json.loads(zlib.decompress(data))

    def seal_text(self, obj) -> str:
        return base64.b64encode(self.seal(obj)).decode()

    def open_text(self, line: str):
        return self.open(base64.b64decode(line))
