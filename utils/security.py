"""Password hashing (PBKDF2-HMAC-SHA256) and input validation utilities."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import string

HASH_ALGORITHM = "pbkdf2_sha256"
HASH_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a 16-byte random salt."""
    if not password:
        raise ValueError("Password cannot be empty.")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        HASH_ITERATIONS,
    )
    return f"{HASH_ALGORITHM}${HASH_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    if not password or not stored_hash:
        return False
    try:
        algorithm, iter_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if algorithm != HASH_ALGORITHM:
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(candidate, expected)


def validate_password_strength(password: str) -> tuple[bool, str]:
    """Validate password length and basic quality rules."""
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."
    return True, ""


def generate_secure_password(length: int = 10) -> str:
    """Generate a readable, strong temporary password."""
    alphabet_upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    alphabet_lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    special = "@#$!"
    chars = [
        secrets.choice(alphabet_upper),
        secrets.choice(alphabet_lower),
        secrets.choice(digits),
        secrets.choice(special),
    ]
    pool = alphabet_upper + alphabet_lower + digits + special
    chars.extend(secrets.choice(pool) for _ in range(max(4, length - 4)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def sanitize_code(value: str) -> str:
    """Normalize SKU / code strings cleanly."""
    allowed = set(string.ascii_uppercase + string.digits + "-_")
    cleaned = "".join(ch for ch in value.strip().upper() if ch in allowed)
    return cleaned
