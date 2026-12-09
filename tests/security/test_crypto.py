import os

import pytest

from security import DecryptionError, decrypt_blob, derive_key, encrypt_blob

KEY = os.urandom(32)


def test_roundtrip():
    assert decrypt_blob(encrypt_blob(b"tajne", KEY), KEY) == b"tajne"


def test_roundtrip_empty_and_aad():
    assert decrypt_blob(encrypt_blob(b"", KEY, b"a"), KEY, b"a") == b""


def test_nonce_prepended_and_unique():
    a, b = encrypt_blob(b"x", KEY), encrypt_blob(b"x", KEY)
    assert a != b and len(a) == 12 + 1 + 16


def test_wrong_key():
    with pytest.raises(DecryptionError):
        decrypt_blob(encrypt_blob(b"x", KEY), os.urandom(32))


def test_wrong_aad():
    with pytest.raises(DecryptionError):
        decrypt_blob(encrypt_blob(b"x", KEY, b"a"), KEY, b"b")


@pytest.mark.parametrize("pos", [0, 12, -1])
def test_tampered(pos):
    blob = bytearray(encrypt_blob(b"dane", KEY))
    blob[pos] ^= 1
    with pytest.raises(DecryptionError):
        decrypt_blob(bytes(blob), KEY)


def test_too_short():
    with pytest.raises(DecryptionError):
        decrypt_blob(b"abc", KEY)


def test_bad_key_length():
    with pytest.raises(ValueError):
        encrypt_blob(b"x", b"short")


def test_derive_key():
    salt = os.urandom(16)
    k = derive_key("haslo", salt)
    assert len(k) == 32 and k == derive_key("haslo", salt)
    assert k != derive_key("haslo", os.urandom(16)) and k != derive_key("inne", salt)
    with pytest.raises(ValueError):
        derive_key("haslo", b"krotka")
