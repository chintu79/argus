"""Authentication primitives, role hierarchy, and credential hashing for ARGUS."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from enum import Enum


class Role(str, Enum):
    """Explicit role hierarchy for API authorization."""

    ADMIN = "ADMIN"
    DEVELOPER = "DEVELOPER"
    READ_ONLY = "READ_ONLY"


# Role permission matrix: higher roles inherit subordinate permissions
ROLE_PERMISSIONS: dict[Role, set[Role]] = {
    Role.ADMIN: {Role.ADMIN, Role.DEVELOPER, Role.READ_ONLY},
    Role.DEVELOPER: {Role.DEVELOPER, Role.READ_ONLY},
    Role.READ_ONLY: {Role.READ_ONLY},
}


def has_sufficient_role(user_role: Role | str, required_role: Role | str) -> bool:
    """Verify whether user_role possesses the required_role privilege level."""
    try:
        u_role = Role(user_role)
        r_role = Role(required_role)
    except ValueError:
        return False
    return r_role in ROLE_PERMISSIONS.get(u_role, set())


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Authenticated user or service identity derived from verified API credentials."""

    principal_id: str
    tenant_id: str
    role: Role
    key_prefix: str
    name: str
    is_dev: bool = False


def hash_api_key(raw_key: str) -> str:
    """Compute cryptographic SHA-256 hash digest of a raw API key.

    For high-entropy 256-bit random keys, SHA-256 provides 128-bit collision
    resistance and 256-bit preimage resistance without introducing slow KDF latency
    on the high-frequency API authentication hot path.
    """
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


def verify_api_key(raw_key: str, stored_hash: str) -> bool:
    """Safely verify raw API key against stored hash in constant time to prevent timing attacks."""
    computed = hash_api_key(raw_key)
    return hmac.compare_digest(computed, stored_hash)


def generate_api_key(is_dev: bool = False) -> tuple[str, str, str]:
    """Generate a high-entropy cryptographically secure API key.

    Returns:
        tuple[raw_key, key_prefix, key_hash]:
            raw_key: Returned ONLY ONCE to the user at creation time.
            key_prefix: First 16 characters for identification in UI/logs.
            key_hash: SHA-256 hex digest to be stored persistently.
    """
    prefix = "argus_dev_" if is_dev else "argus_live_"
    entropy = secrets.token_hex(32)  # 256 bits of entropy
    raw_key = f"{prefix}{entropy}"
    key_prefix = raw_key[:16]
    key_hash = hash_api_key(raw_key)
    return raw_key, key_prefix, key_hash
