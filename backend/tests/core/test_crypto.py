import pytest
from cryptography.fernet import Fernet

from app.core.crypto import decrypt_password, encrypt_password


def test_roundtrip():
    plaintext = "super-secret-password-123!"
    assert decrypt_password(encrypt_password(plaintext)) == plaintext


def test_different_plaintexts_produce_different_ciphertexts():
    ct1 = encrypt_password("password1")
    ct2 = encrypt_password("password2")
    assert ct1 != ct2


def test_same_plaintext_produces_different_ciphertexts():
    # Fernet includes a random IV — same input should not produce same output
    ct1 = encrypt_password("same")
    ct2 = encrypt_password("same")
    assert ct1 != ct2


def test_decrypt_wrong_key_raises():
    other_key = Fernet.generate_key().decode()
    ciphertext = Fernet(other_key.encode()).encrypt(b"secret").decode()
    with pytest.raises(ValueError, match="Could not decrypt database credential"):
        decrypt_password(ciphertext)


def test_decrypt_plaintext_raises():
    with pytest.raises(ValueError, match="Could not decrypt database credential"):
        decrypt_password("not-a-valid-fernet-token")


def test_empty_string_roundtrip():
    assert decrypt_password(encrypt_password("")) == ""
