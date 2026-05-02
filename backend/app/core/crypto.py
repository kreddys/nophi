"""Authenticated symmetric encryption for target database credentials.

Passwords are encrypted with Fernet (AES-128-CBC + HMAC-SHA256) before
being written to PostgreSQL and decrypted in memory only when a connection
is needed. The plaintext never touches the database.
"""

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _fernet() -> Fernet:
    return Fernet(settings.DB_ENCRYPTION_KEY.encode())


def encrypt_password(plaintext: str) -> str:
    """Return an encrypted, URL-safe base64 token."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_password(ciphertext: str) -> str:
    """Decrypt a token produced by encrypt_password.

    Raises ValueError if the token is invalid or was encrypted with a
    different key (e.g. a plaintext password left over from before this
    feature was added).
    """
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise ValueError(
            "Could not decrypt database credential. "
            "If this database was registered before encryption was enabled, "
            "please delete and re-register it."
        ) from exc
