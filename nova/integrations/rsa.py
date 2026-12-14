"""RS256 (RSASSA-PKCS1-v1_5 with SHA-256) signature checking. Verification is modular exponentiation, so it is done
with ``pow`` and ``hashlib``, no crypto library. Nova only ever verifies: it holds no private key."""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass

_SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")  # DER DigestInfo prefix for SHA-256


@dataclass
class PublicKey:
    modulus: int
    exponent: int


def rsa_verify(key: PublicKey, message: bytes, signature_b64: str) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256: sig^e mod n is the padded digest of the message."""
    try:
        sig = base64.b64decode(signature_b64 or "", validate=True)
    except ValueError:
        return False
    k = (key.modulus.bit_length() + 7) // 8
    if not sig or len(sig) != k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= key.modulus:
        return False
    em = pow(s, key.exponent, key.modulus).to_bytes(k, "big")
    t = _SHA256_INFO + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        return False
    return hmac.compare_digest(em, b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t)
