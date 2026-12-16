from __future__ import annotations

"""Local accounts: hashed passwords and hashed session tokens.

Passwords use PBKDF2-HMAC-SHA256 with a per user random salt from the
standard library. Plaintext passwords are never stored or logged.
Session tokens are random, only their SHA-256 hash is stored, and the
cookie is HttpOnly with SameSite=Lax.
"""

import hashlib
import hmac
import secrets

# Keep this high enough for current password-storage guidance while
# accepting older hashes whose iteration count is stored with the record.
ITERATIONS = 600_000
MAX_VERIFY_ITERATIONS = 2_000_000
SALT_BYTES = 16
DIGEST_BYTES = hashlib.sha256().digest_size
SESSION_DAYS = 30


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations_text, salt_hex, digest_hex = stored.split("$")
        iterations = int(iterations_text)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        if (scheme != "pbkdf2_sha256" or iterations < 1 or
                iterations > MAX_VERIFY_ITERATIONS or len(salt) != SALT_BYTES or
                len(expected) != DIGEST_BYTES):
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except (ValueError, AttributeError, TypeError):
        return False


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
