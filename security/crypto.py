"""Module I: Cryptographic utilities for backup encryption and integrity verification."""

import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


_FIXED_APP_SALT = b"continuity-x-backup-kdf-salt-v1"


def derive_fernet_key(passphrase: str) -> bytes:
    """Derive a 32-byte URL-safe Fernet key from configured passphrase using PBKDF2-HMAC-SHA256."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_FIXED_APP_SALT,
        iterations=100_000,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def encrypt_bytes(plaintext: bytes, passphrase: str) -> bytes:
    """Encrypt bytes using authenticated Fernet (AES-128-CBC + HMAC-SHA256)."""
    token = Fernet(derive_fernet_key(passphrase)).encrypt(plaintext)
    return token


def decrypt_bytes(ciphertext: bytes, passphrase: str) -> bytes:
    """Decrypt and verify integrity of Fernet-encrypted bytes."""
    try:
        return Fernet(derive_fernet_key(passphrase)).decrypt(ciphertext)
    except InvalidToken as exc:
        raise ValueError("Backup decryption failed: invalid key or tampered ciphertext") from exc


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
