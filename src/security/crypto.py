"""AES-256-GCM i derywacja klucza z hasła (scrypt)."""

from __future__ import annotations

import hashlib
import logging
import os
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import DecryptionError

NONCE_LEN = 12
TAG_LEN = 16
KEY_LEN = 32
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
MIN_SALT_LEN = 16
SCRYPT_MAXMEM = 128 * 1024 * 1024
perf_logger = logging.getLogger("perf")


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


def scrypt_raw(
    secret: bytes, salt: bytes, n: int, r: int, p: int, dklen: int, op: str
) -> bytes:
    """scrypt z pomiarem czasu (log `perf`: tylko nazwa operacji i czas, nigdy dane wejściowe)."""
    started = time.perf_counter()
    try:
        return hashlib.scrypt(
            secret, salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAXMEM, dklen=dklen
        )
    finally:
        perf_logger.info(
            "perf stage=scrypt op=%s seconds=%.6f n=%d", op, time.perf_counter() - started, n
        )


def derive_key(passphrase: str, salt: bytes) -> bytes:
    """32-bajtowy klucz z hasła (scrypt N=2^15, r=8, p=1). Sól min. 16 B."""
    if len(salt) < MIN_SALT_LEN:
        raise ValueError("Sól musi mieć co najmniej 16 bajtów.")
    return scrypt_raw(
        passphrase.encode("utf-8"), salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, KEY_LEN, "derive_key"
    )


def _random_nonce() -> bytes:
    return os.urandom(NONCE_LEN)
