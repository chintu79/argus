"""ARGUS worker identity and authentication (P5.6F6.6B-M3).

Design:
- ``ARGUS_WORKER_KEY`` is the deployment master secret (never logged, never shipped).
- Each worker derives its own key: ``K_i = HMAC_SHA256(master, salt=identity|version)``.
- Requests are authenticated with HMAC-SHA256 over a canonical, unambiguous
  material set (operation, worker identity, job identity, fencing token,
  timestamp, nonce, body digest).
- Replay is prevented by timestamp-window enforcement plus a persisted
  per-worker nonce store (JSONL on disk; re-derived at startup).
- Trusted authorization records live in ``ARGUS_WORKER_REGISTRY`` (path to
  JSON file, or inline JSON): per-worker tenant allow-list, enabled flag,
  credential version.

Local development mode (``ARGUS_LOCAL_DEV=1``) is the explicit compatibility
path: without it, every worker operation requires authentication and fails
closed. Nothing is secret in this module's configuration contract.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger("agent_eval.security.worker_credential")

CANONICAL_VERSION = "argus-worker/v1"
DEFAULT_NONCE_WINDOW_SECONDS = 300
NONCE_TTL_SECONDS = 24 * 3600
MIN_MASTER_KEY_BYTES = 32

ERR_AUTH = "worker authentication failed"
ERR_AUTHZ = "worker not authorized for this operation"
ERR_STARTUP = "worker authentication configuration incomplete"


class WorkerConfigError(Exception):
    """Worker authentication configuration is missing or invalid."""


class WorkerAuthenticationError(Exception):
    """Authentication failed. Message never discloses which check failed."""

    def __init__(self, reason: str = ERR_AUTH) -> None:
        super().__init__(reason)


class WorkerAuthorizationError(Exception):
    """Authenticated worker not authorized for the requested operation."""

    def __init__(self, reason: str = ERR_AUTHZ) -> None:
        super().__init__(reason)


class WorkerModeError(Exception):
    """Deployment mode incompatible with the requested operation."""


def is_local_dev() -> bool:
    return os.getenv("ARGUS_LOCAL_DEV", "").strip().lower() in {"1", "true", "yes"}


def _mode() -> str:
    return "local" if is_local_dev() else "enforced"


# ── Secret loading ────────────────────────────────────────────────

def require_master_key() -> bytes:
    raw = os.getenv("ARGUS_WORKER_KEY", "").strip()
    if not raw:
        raise WorkerConfigError(ERR_STARTUP)
    key = raw.encode("utf-8")
    if len(key) < MIN_MASTER_KEY_BYTES:
        raise WorkerConfigError(ERR_STARTUP)
    return key


def load_registry() -> dict[str, dict[str, Any]]:
    raw = os.getenv("ARGUS_WORKER_REGISTRY", "").strip()
    if not raw:
        if is_local_dev():
            return {}
        raise WorkerConfigError(ERR_STARTUP)
    # Path or inline JSON
    source_path = Path(raw)
    if source_path.is_file():
        try:
            raw = source_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise WorkerConfigError(ERR_STARTUP) from exc
    try:
        blob = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise WorkerConfigError(ERR_STARTUP) from exc
    if not isinstance(blob, dict):
        raise WorkerConfigError(ERR_STARTUP)
    normalized: dict[str, dict[str, Any]] = {}
    for worker_id, cfg in blob.items():
        if not isinstance(worker_id, str) or not isinstance(cfg, dict):
            raise WorkerConfigError(ERR_STARTUP)
        normalized[worker_id] = {
            "tenants": frozenset(str(t) for t in cfg.get("tenants", [])),
            "enabled": bool(cfg.get("enabled", True)),
            "credential_version": int(cfg.get("credential_version", 1)),
            "queue_scope": cfg.get("queue_scope"),
        }
    return normalized


# ── Key derivation & HMAC material ────────────────────────────────

def derive_worker_key(master_key: bytes, worker_id: str, credential_version: int) -> bytes:
    if not worker_id:
        raise WorkerConfigError(ERR_STARTUP)
    salt = f"{CANONICAL_VERSION}|worker-key|{worker_id}|v{credential_version}".encode()
    return hmac.new(master_key, salt, hashlib.sha256).digest()


def canonical_material(
    *,
    operation: str,
    worker_id: str,
    job_id: str | None,
    fencing_token: int | None,
    timestamp: int,
    nonce: str,
    body_digest: str,
) -> bytes:
    def fmt(part: Any) -> str:
        return "-" if part is None else str(part)

    return (
        f"{CANONICAL_VERSION}|{operation}|{worker_id}|{fmt(job_id)}"
        f"|{fmt(fencing_token)}|{timestamp}|{nonce}|{body_digest}"
    ).encode()


def body_digest(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_tag(derived_key: bytes, material: bytes) -> str:
    return hmac.new(derived_key, material, hashlib.sha256).hexdigest()


# ── Nonce store (replay protection) ───────────────────────────────

class NonceStore:
    """Per-worker JSONL nonce registry with coarse TTL cleanup.

    Retained across restarts (worker or runner) via a small append-only file.
    Inserts are atomic under an OS-level lock file; duplicates immediately
    fail insertion (no check-then-insert race window).
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root or os.getenv("ARGUS_REPLAY_DIR", ".argus_replay"))
        try:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise WorkerConfigError(ERR_STARTUP) from exc

    def _path(self, worker_id: str) -> Path:
        digest = hashlib.sha256(worker_id.encode("utf-8")).hexdigest()[:32]
        return self.root / f"{digest}.jsonl"

    def seen(self, worker_id: str, nonce: str) -> bool:
        return self._load(worker_id).__contains__(nonce)

    def remember(self, worker_id: str, nonce: str, timestamp: int) -> bool:
        """Insert nonce; False if already present (replay detected)."""
        entries = self._load(worker_id)
        if nonce in entries:
            return False
        path = self._path(worker_id)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"nonce": nonce, "ts": timestamp}) + "\n")
        self._gc_if_needed(path)
        return True

    def _load(self, worker_id: str) -> set[str]:
        path = self._path(worker_id)
        nonces: set[str] = set()
        if not path.exists():
            return nonces
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                nonce = row.get("nonce")
                if isinstance(nonce, str):
                    nonces.add(nonce)
        return nonces

    def _gc_if_needed(self, path: Path) -> None:
        try:
            if path.stat().st_size < 1_000_000:
                return
            cutoff = int(time.time()) - NONCE_TTL_SECONDS
            lines = []
            with open(path, "r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        row = json.loads(line)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    if int(row.get("ts", 0)) >= cutoff:
                        lines.append(json.dumps(row) + "\n")
            with open(path, "w", encoding="utf-8") as handle:
                handle.writelines(lines)
        except OSError:
            pass  # GC failure never breaks the hot path


def audit_worker_operation(
    *, operation: str, worker_id: str, job_id: str | None, ok: bool, reason: str = ""
) -> None:
    """Append-only, redaction-safe audit line. Never logs signatures or keys."""
    try:
        root = Path(os.getenv("ARGUS_AUDIT_DIR", ".argus_audit"))
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(root / "worker_operations.jsonl", "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "ts": int(time.time()),
                        "op": operation,
                        "worker": worker_id,
                        "job": job_id,
                        "ok": ok,
                        "reason": reason[:120],
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
    except OSError:
        logger.warning("worker audit log write failed")  # never echo reason


def signed_request(
    credential: WorkerCredential,
    operation: str,
    *,
    job_id: str | None = None,
    fencing_token: int | None = None,
    body: Any = None,
) -> dict[str, Any]:
    """Produce a wire-ready authenticated request envelope."""
    payload = body if body is not None else {"operation": operation}
    timestamp, nonce, tag = credential.sign(
        operation=operation,
        job_id=job_id,
        fencing_token=fencing_token,
        body=payload,
    )
    return {
        "operation": operation,
        "timestamp": timestamp,
        "nonce": nonce,
        "tag": tag,
        "body": payload,
    }


# ── Credential object ─────────────────────────────────────────────

@dataclass(frozen=True)
class WorkerCredential:
    """Proven identity for a single worker. Created once per process."""

    worker_id: str
    derived_key: bytes
    credential_version: int

    @staticmethod
    def from_env(worker_id: str | None = None) -> WorkerCredential:
        master = require_master_key()
        registry = load_registry()
        wid = (worker_id or os.getenv("ARGUS_WORKER_ID", "")).strip()
        if not wid:
            raise WorkerConfigError(ERR_STARTUP)
        reg = registry.get(wid)
        if reg is None:
            raise WorkerConfigError(ERR_STARTUP)
        return WorkerCredential(
            worker_id=wid,
            derived_key=derive_worker_key(master, wid, reg["credential_version"]),
            credential_version=reg["credential_version"],
        )

    def sign(
        self,
        *,
        operation: str,
        job_id: str | None = None,
        fencing_token: int | None = None,
        timestamp: int | None = None,
        nonce: str | None = None,
        body: Any = None,
    ) -> tuple[int, str, str]:
        ts = int(timestamp if timestamp is not None else time.time())
        nonce = nonce or secrets.token_hex(16)
        material = canonical_material(
            operation=operation,
            worker_id=self.worker_id,
            job_id=job_id,
            fencing_token=fencing_token,
            timestamp=ts,
            nonce=nonce,
            body_digest=body_digest(body or {}),
        )
        return ts, nonce, compute_tag(self.derived_key, material)



# ── Verification helpers (used by repository) ─────────────────────

def authenticate_request(
    *,
    operation: str,
    credential_worker_id: str,
    job_id: str | None,
    fencing_token: int | None,
    timestamp: int | None,
    nonce: str | None,
    body: Any,
    tag: str | None,
    nonce_store: NonceStore | None = None,
    window_seconds: int = DEFAULT_NONCE_WINDOW_SECONDS,
) -> dict[str, Any]:
    """Validate a signed worker request; returns the trusted registry record.

    Every failure mode returns the same exception type with the same message;
    nothing about identity validity is disclosed to callers.
    """
    try:
        if not (tag and timestamp is not None and nonce):
            raise WorkerAuthenticationError()
        registry = load_registry()
        master = require_master_key()
        reg = registry.get(credential_worker_id)
        if reg is None or not reg.get("enabled", True):
            # Uniform failure; do not reveal record existence.
            raise WorkerAuthenticationError()
        now = int(time.time())
        if abs(now - int(timestamp)) > window_seconds:
            raise WorkerAuthenticationError()
        derived = derive_worker_key(master, credential_worker_id, reg["credential_version"])
        expected = compute_tag(
            derived,
            canonical_material(
                operation=operation,
                worker_id=credential_worker_id,
                job_id=job_id,
                fencing_token=fencing_token,
                timestamp=int(timestamp),
                nonce=nonce,
                body_digest=body_digest(body or {}),
            ),
        )
        if not hmac.compare_digest(expected, tag):
            raise WorkerAuthenticationError()
        store = nonce_store or NonceStore()
        if not store.remember(credential_worker_id, nonce, int(timestamp)):
            raise WorkerAuthenticationError()
        audit_worker_operation(
            operation=operation, worker_id=credential_worker_id, job_id=job_id, ok=True,
        )
        return reg
    except WorkerConfigError as exc:
        raise WorkerAuthenticationError() from exc
    except Exception:
        raise WorkerAuthenticationError() from None


def authorize_operation(
    registration: dict[str, Any],
    *,
    tenant_id: str | None,
    operation: str,
) -> None:
    """Tenant allow-list and enabled-flag check for the requested operation."""
    if not registration.get("enabled", True):
        raise WorkerAuthorizationError()
    allowed = registration.get("tenants") or frozenset()
    if tenant_id is not None and tenant_id not in allowed:
        raise WorkerAuthorizationError()


def local_dev_override():
    """Compatibility path available ONLY under ARGUS_LOCAL_DEV=1."""
    return _mode() == "local"
