"""Explicit persisted human identities for persistence regression fixtures."""

import json
import os
from unittest.mock import patch
from uuid import uuid4

from agent_eval.security.auth import generate_api_key
from agent_eval.security.session_access import authenticate_cli
from agent_eval.storage.database import immediate_session_scope, session_scope
from agent_eval.storage.models import APICredentialModel, EvaluationSessionModel


def human_context(service, tenant="default_tenant", role="DEVELOPER"):
    key, prefix, digest = generate_api_key()
    with immediate_session_scope(service._session_factory) as db:
        db.add(
            APICredentialModel(
                credential_id=f"fixture-{uuid4().hex}",
                tenant_id=tenant,
                role=role,
                key_prefix=prefix,
                key_hash=digest,
                name="Regression fixture",
            )
        )
    with patch.dict(os.environ, {"ARGUS_API_KEY": key}):
        return authenticate_cli(service._session_factory)


def local_reader(service):
    return service.bind_access(authenticate_cli(service._session_factory))


def raw_record(service, sid):
    """Privileged fixture inspection, never an ordinary repository bypass."""
    with session_scope(service._session_factory) as db:
        row = db.get(EvaluationSessionModel, sid)
        db.expunge(row)
        return row


def migrate_fixture(service, sid, tenant):
    from agent_eval.probes.access import SessionAccessService

    context = human_context(service, tenant, "ADMIN")
    with patch.dict(
        os.environ, {"ARGUS_CLI_ADMIN_PRINCIPALS": context.principal.principal_id}
    ):
        SessionAccessService(service._session_factory, context).migrate_ownership(
            sid,
            assigned_tenant=tenant,
            reason="Explicit regression fixture ownership",
        )


def worker_credential(monkeypatch, worker_id, tenant):
    from agent_eval.security.worker_credential import WorkerCredential

    monkeypatch.setenv(
        "ARGUS_WORKER_KEY", "regression-machine-credential-material-0000000000"
    )
    monkeypatch.setenv(
        "ARGUS_WORKER_REGISTRY", json.dumps({worker_id: {"tenants": [tenant]}})
    )
    return WorkerCredential.from_env(worker_id)
