"""Authentication tokens, password hashing and role rules (SEC-001, SEC-006, SEC-007).

SSO (SAML/OIDC) and LDAP are integration points: place a reverse proxy or an OIDC
middleware in front and map the verified identity to a PulmoHub user. The built-in
local login exists for development, tests and break-glass administration.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

ROLES = {
    "admin", "pulmonologist", "technologist", "sleep_technologist", "respiratory_therapist",
    "clinician", "scheduler", "biomedical", "researcher", "registry", "auditor",
    "safety_officer",
}
# Roles that may read clinical results (FR-041). Others need break-glass (SEC-005).
CLINICAL_READ = {
    "pulmonologist", "technologist", "sleep_technologist", "respiratory_therapist",
    "clinician", "admin_clinical", "safety_officer",
}
SIGN_ROLES = {"pulmonologist"}
EXPORT_ROLES = {"researcher", "registry"}
ADMIN_ROLES = {"admin", "biomedical"}


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_b64, _ = stored.split("$", 1)
        salt = base64.b64decode(salt_b64)
    except Exception:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def validate_roles(roles: list[str]) -> None:
    """SEC-006: administer, sign and export roles must be held by different people."""
    unknown = set(roles) - ROLES
    if unknown:
        raise ValueError(f"unknown roles: {sorted(unknown)}")
    held = [
        bool(set(roles) & ADMIN_ROLES),
        bool(set(roles) & SIGN_ROLES),
        bool(set(roles) & EXPORT_ROLES),
    ]
    if all(held):
        raise ValueError("one user cannot hold administer, sign and export roles together (SEC-006)")


def make_token(secret: str, username: str, ttl_s: int, mfa: bool = False) -> str:
    body = {"sub": username, "exp": int(time.time()) + ttl_s, "mfa": mfa}
    raw = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def read_token(secret: str, token: str) -> dict | None:
    try:
        raw, sig = token.rsplit(".", 1)
        good = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        pad = "=" * (-len(raw) % 4)
        body = json.loads(base64.urlsafe_b64decode(raw + pad))
        if body["exp"] < time.time():  # idle/absolute timeout (SEC-007)
            return None
        return body
    except Exception:
        return None


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
