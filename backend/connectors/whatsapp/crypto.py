"""Authenticated token encryption for Meta WhatsApp credentials.

Dependency-free authenticated stream encryption (HMAC-SHA256 CTR + HMAC tag)
using Python standard library. Encrypts sensitive API tokens and secrets at rest
using ESTATEIQ_JWT_SECRET.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from config.settings import settings


class TokenCryptoError(Exception):
    """Raised when token decryption or authentication fails."""


def _get_encryption_key() -> bytes:
    secret = (settings.jwt_secret or "").strip()
    if not secret:
        raise RuntimeError("ESTATEIQ_JWT_SECRET is not configured.")
    return hmac.new(
        b"pondo-whatsapp-token-v1",
        secret.encode("utf-8"),
        hashlib.sha256,
    ).digest()


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret string and return a URL-safe base64 string."""
    if not plaintext:
        return ""
    key = _get_encryption_key()
    raw_data = plaintext.encode("utf-8")
    iv = secrets.token_bytes(16)

    # Keystream generation (HMAC-CTR mode)
    keystream = bytearray()
    counter = 0
    while len(keystream) < len(raw_data):
        block = hmac.new(
            key,
            iv + counter.to_bytes(4, "big"),
            hashlib.sha256,
        ).digest()
        keystream.extend(block)
        counter += 1

    ciphertext = bytes(a ^ b for a, b in zip(raw_data, keystream[: len(raw_data)]))
    tag = hmac.new(key, iv + ciphertext, hashlib.sha256).digest()

    combined = iv + tag + ciphertext
    return base64.urlsafe_b64encode(combined).decode("ascii")


def decrypt_secret(encrypted_token: str) -> str:
    """Verify and decrypt a secret string."""
    if not encrypted_token:
        return ""
    key = _get_encryption_key()
    try:
        combined = base64.urlsafe_b64decode(encrypted_token.encode("ascii"))
    except Exception as exc:
        raise TokenCryptoError("Invalid token encoding.") from exc

    if len(combined) < 48:  # 16 bytes IV + 32 bytes SHA256 tag
        raise TokenCryptoError("Corrupted token payload.")

    iv = combined[:16]
    expected_tag = combined[16:48]
    ciphertext = combined[48:]

    actual_tag = hmac.new(key, iv + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(actual_tag, expected_tag):
        raise TokenCryptoError("Token authentication failed (tampered or invalid secret).")

    keystream = bytearray()
    counter = 0
    while len(keystream) < len(ciphertext):
        block = hmac.new(
            key,
            iv + counter.to_bytes(4, "big"),
            hashlib.sha256,
        ).digest()
        keystream.extend(block)
        counter += 1

    decrypted_bytes = bytes(a ^ b for a, b in zip(ciphertext, keystream[: len(ciphertext)]))
    try:
        return decrypted_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TokenCryptoError("Failed to decode decrypted token.") from exc
