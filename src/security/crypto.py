"""AES-256-GCM i derywacja klucza z hasła (scrypt)."""

from __future__ import annotations

import hashlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import DecryptionError

NONCE_LEN = 12
TAG_LEN = 16
KEY_LEN = 32
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
MIN_SALT_LEN = 16


def _check_key(key: bytes) -> None:
    if not isinstance(key, bytes | bytearray) or len(key) != KEY_LEN:
        raise ValueError("Klucz musi mieć dokładnie 32 bajty.")


def encrypt_blob(data: bytes, key: bytes, aad: bytes = b"") -> bytes:
    """AES-256-GCM. Wynik: nonce (12 B) + szyfrogram + tag. Nonce losowy dla każdego wywołania."""
    _check_key(key)
    nonce = _random_nonce()
    return nonce + AESGCM(bytes(key)).encrypt(nonce, data, aad)


def decrypt_blob(blob: bytes, key: bytes, aad: bytes = b"") -> bytes:
    """Odwrotność `encrypt_blob`. DecryptionError: zły klucz/AAD albo zmanipulowane dane."""
    _check_key(key)
    if len(blob) < NONCE_LEN + TAG_LEN:
        raise DecryptionError("Nieprawidłowy blob.")
    try:
        return AESGCM(bytes(key)).decrypt(blob[:NONCE_LEN], blob[NONCE_LEN:], aad)
    except InvalidTag:
        raise DecryptionError("Deszyfrowanie nie powiodło się.") from None


def derive_key(passphrase: str, salt: bytes) -> bytes:
    """32-bajtowy klucz z hasła (scrypt N=2^15, r=8, p=1). Sól min. 16 B."""
    if len(salt) < MIN_SALT_LEN:
        raise ValueError("Sól musi mieć co najmniej 16 bajtów.")
    return hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=128 * 1024 * 1024,
        dklen=KEY_LEN,
    )


def _random_nonce() -> bytes:
    import os

    return os.urandom(NONCE_LEN)
