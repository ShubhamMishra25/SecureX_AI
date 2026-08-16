import pytest

from app.services.pseudonymization import Crypto, generate_key


@pytest.fixture
def fkey():
    return generate_key()


def test_generate_key_is_fernet_key(fkey):
    assert len(fkey) == 44
    assert fkey.endswith("=")


def test_crypto_disabled_decrypts_plaintext():
    crypto = Crypto("")
    assert crypto.enabled is False
    assert crypto.decrypt(b"EMP_001") == "EMP_001"


def test_fernet_roundtrip(fkey):
    crypto = Crypto(fkey)
    assert crypto.enabled is True
    token = crypto.encrypt("EMP_001")
    assert token != b"EMP_001"
    assert crypto.decrypt(token) == "EMP_001"


def test_legacy_plaintext_decrypts_when_key_enabled(fkey):
    crypto = Crypto(fkey)
    assert crypto.decrypt(b"EMP_001") == "EMP_001"