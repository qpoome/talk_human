from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

PBKDF2_ITERATIONS = 200_000
SECRET_ENC_PREFIX = "enc:v1:"


def _build_fernet(secret_key: str) -> Fernet:
    key_material = hashlib.sha256(f"talk-human:settings:v1:{secret_key}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_material))


def encrypt_secret(plaintext: str, secret_key: str) -> str:
    """Encrypt a secret value for storage in system_settings using Fernet (AES-128-CBC + HMAC-SHA256)."""
    if not plaintext:
        return ""
    if plaintext.startswith(SECRET_ENC_PREFIX):
        return plaintext
    token = _build_fernet(secret_key).encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{SECRET_ENC_PREFIX}{token}"


def decrypt_secret(stored: str, secret_key: str) -> str:
    """Decrypt a stored secret value; transparently returns legacy plaintext rows if not prefixed."""
    if not stored:
        return ""
    if not stored.startswith(SECRET_ENC_PREFIX):
        return stored
    token = stored[len(SECRET_ENC_PREFIX) :].encode("ascii")
    try:
        return _build_fernet(secret_key).decrypt(token).decode("utf-8")
    except (InvalidToken, ValueError):
        logger.warning(
            "Failed to decrypt stored secret in system_settings (SECRET_KEY may have changed); ignoring value."
        )
        return ""


def hash_password(password: str) -> str:
    """Hash a password using stdlib PBKDF2-HMAC-SHA256 (portable across all Python versions)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt_hex, dk_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def generate_short_code(length: int = 8) -> str:
    """Generate a URL-safe uppercase binding/login code (easy to type in LINE/Slack)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_group_id() -> str:
    return f"grp_{secrets.token_hex(4)}"


def generate_user_id() -> str:
    return f"usr_{secrets.token_hex(6)}"


def sign_session_cookie(user_id: str, secret_key: str, ttl_seconds: int = 86400 * 7) -> str:
    payload = {
        "uid": user_id,
        "exp": int(time.time()) + ttl_seconds,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session_cookie(token: str | None, secret_key: str) -> str | None:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(secret_key.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        uid = payload.get("uid")
        return str(uid) if uid else None
    except Exception:
        return None


def sign_oauth_state(data: dict[str, str], secret_key: str, ttl_seconds: int = 600) -> str:
    payload = {**data, "exp": int(time.time()) + ttl_seconds}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_oauth_state(state: str | None, secret_key: str) -> dict[str, str] | None:
    if not state or "." not in state:
        return None
    raw, sig = state.rsplit(".", 1)
    expected = hmac.new(secret_key.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return {k: str(v) for k, v in payload.items() if k != "exp"}
    except Exception:
        return None
