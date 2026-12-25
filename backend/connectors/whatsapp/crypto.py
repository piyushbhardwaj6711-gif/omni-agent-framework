"""Authenticated token encryption for Meta WhatsApp credentials.

Dependency-free authenticated stream encryption using Python standard library:
- Versioned ``v1:`` format with separate HKDF-SHA256 derived ``enc_key`` and
  ``mac_key`` plus optional AAD binding (e.g., ``workspace_id:field``).
- Uses dedicated ``ESTATEIQ_ENCRYPTION_KEY`` when configured (recommended in
  production) and falls back to ``ESTATEIQ_JWT_SECRET`` in development / for
  legacy ciphertext decryption compatibility.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from config.settings import settings

_V1_PREFIX = "v1:"


class TokenCryptoError(Exception):
    """Raised when token decryption or authentication fails."""


def _hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """Minimal RFC 5869 HKDF-SHA256 using stdlib only."""
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    okm = bytearray()
    previous = b""
    counter = 1
    while len(okm) < length:
        previous = hmac.new(prk, previous + info + bytes([counter]), hashlib.sha256).digest()
        okm.extend(previous)
        counter += 1
    return bytes(okm[:length])


def _root_secrets_for_decrypt() -> list[str]:
    candidates: list[str] = []
    enc = (getattr(settings, "encryption_key", "") or "").strip()
    jwt = (settings.jwt_secret or "").strip()
    if enc:
        candidates.append(enc)
    if jwt and jwt not in candidates:
        candidates.append(jwt)
    if not candidates:
        raise RuntimeError("ESTATEIQ_ENCRYPTION_KEY or ESTATEIQ_JWT_SECRET is not configured.")
    return candidates


def _primary_root_secret() -> str:
    enc = (getattr(settings, "encryption_key", "") or "").strip()
    if enc:
        return enc
    jwt = (settings.jwt_secret or "").strip()
    if not jwt:
        raise RuntimeError("ESTATEIQ_ENCRYPTION_KEY or ESTATEIQ_JWT_SECRET is not configured.")
    return jwt


def _derive_v1_keys(root_secret: str) -> tuple[bytes, bytes]:
    ikm = root_secret.encode("utf-8")
    salt = b"pondo-whatsapp-crypto-v1-salt"
    enc_key = _hkdf_sha256(ikm, salt, b"pondo-wa-enc-key-v1", 32)
    mac_key = _hkdf_sha256(ikm, salt, b"pondo-wa-mac-key-v1", 32)
    return enc_key, mac_key


def _derive_legacy_key(root_secret: str) -> bytes:
    return hmac.new(
        b"pondo-whatsapp-token-v1",
        root_secret.encode("utf-8"),
        hashlib.sha256,
    ).digest()


def _ctr_keystream(enc_key: bytes, iv: bytes, length: int) -> bytes:
    keystream = bytearray()
    counter = 0
    while len(keystream) < length:
        block = hmac.new(
            enc_key,
            iv + counter.to_bytes(4, "big"),
            hashlib.sha256,
        ).digest()
        keystream.extend(block)
        counter += 1
    return bytes(keystream[:length])


def _mac_v1(mac_key: bytes, iv: bytes, ciphertext: bytes, aad_bytes: bytes) -> bytes:
    aad_len = len(aad_bytes).to_bytes(4, "big")
    return hmac.new(
        mac_key,
        b"v1" + aad_len + aad_bytes + iv + ciphertext,
        hashlib.sha256,
    ).digest()


def encrypt_secret(plaintext: str, aad: str = "") -> str:
    """Encrypt a secret string into a versioned URL-safe token (with optional AAD)."""
    if not plaintext:
        return ""
    enc_key, mac_key = _derive_v1_keys(_primary_root_secret())
    raw_data = plaintext.encode("utf-8")
    aad_bytes = (aad or "").encode("utf-8")
    iv = secrets.token_bytes(16)

    keystream = _ctr_keystream(enc_key, iv, len(raw_data))
    ciphertext = bytes(a ^ b for a, b in zip(raw_data, keystream))
    tag = _mac_v1(mac_key, iv, ciphertext, aad_bytes)

    combined = iv + tag + ciphertext
    return _V1_PREFIX + base64.urlsafe_b64encode(combined).decode("ascii")


def decrypt_secret(encrypted_token: str, aad: str = "") -> str:
    """Verify and decrypt a v1: or legacy encrypted secret string."""
    if not encrypted_token:
        return ""
    roots = _root_secrets_for_decrypt()
    is_v1 = encrypted_token.startswith(_V1_PREFIX)
    encoded = encrypted_token[len(_V1_PREFIX):] if is_v1 else encrypted_token
    try:
        combined = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except Exception as exc:
        raise TokenCryptoError("Invalid token encoding.") from exc

    if len(combined) < 48:  # 16 bytes IV + 32 bytes SHA256 tag
        raise TokenCryptoError("Corrupted token payload.")

    iv = combined[:16]
    expected_tag = combined[16:48]
    ciphertext = combined[48:]

    if is_v1:
        aad_bytes = (aad or "").encode("utf-8")
        for root in roots:
            enc_key, mac_key = _derive_v1_keys(root)
            actual_tag = _mac_v1(mac_key, iv, ciphertext, aad_bytes)
            if hmac.compare_digest(actual_tag, expected_tag):
                keystream = _ctr_keystream(enc_key, iv, len(ciphertext))
                decrypted_bytes = bytes(a ^ b for a, b in zip(ciphertext, keystream))
                try:
                    return decrypted_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise TokenCryptoError("Failed to decode decrypted token.") from exc
        raise TokenCryptoError("Token authentication failed (tampered or invalid secret).")

    # Legacy pre-v1 format (no AAD, shared key)
    for root in roots:
        legacy_key = _derive_legacy_key(root)
        actual_tag = hmac.new(legacy_key, iv + ciphertext, hashlib.sha256).digest()
        if hmac.compare_digest(actual_tag, expected_tag):
            keystream = _ctr_keystream(legacy_key, iv, len(ciphertext))
            decrypted_bytes = bytes(a ^ b for a, b in zip(ciphertext, keystream))
            try:
                return decrypted_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise TokenCryptoError("Failed to decode decrypted token.") from exc
    raise TokenCryptoError("Token authentication failed (tampered or invalid secret).")
