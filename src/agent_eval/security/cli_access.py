"""CLI adapters for verified session, artifact and operator access."""

from __future__ import annotations

import os
from functools import wraps
from pathlib import Path

import click

from agent_eval.security.audit import SecurityAuditLogger
from agent_eval.security.session_access import (
    SessionAccessDenied,
    authenticate_cli,
    authorized_transaction,
    explicit_local_mode,
)
from agent_eval.storage.database import (
    create_engine_func,
    create_session_factory,
    database_exists,
)


def existing_factory(url):
    # Public read/control paths never initialize or migrate a database.
    if not database_exists(url):
        raise SessionAccessDenied()
    return create_session_factory(create_engine_func(url))


def session_service(url):
    from agent_eval.probes.access import SessionAccessService

    ctx = click.get_current_context(silent=True)
    options = (ctx.find_root().obj or {}) if ctx else {}
    try:
        factory = existing_factory(url)
        access = authenticate_cli(
            factory,
            credential_file=options.get("credential_file"),
            requested_tenant=options.get("tenant_id"),
        )
        return SessionAccessService(factory, access)
    except Exception:
        raise click.ClickException("Session access not authorized") from None


def evaluation_service(url):
    """An explicit default-tenant local evaluation may initialize its own database."""
    if not database_exists(url):
        ctx = click.get_current_context()
        options = ctx.find_root().obj or {}
        if (
            not explicit_local_mode()
            or os.getenv("ARGUS_API_KEY")
            or options.get("credential_file")
            or options.get("tenant_id") not in {None, "default_tenant"}
        ):
            raise SessionAccessDenied()
        from agent_eval.probes.persistence import SessionPersistenceService

        SessionPersistenceService.from_database_url(url)
    return session_service(url)


def require_operator(target_url=None):
    from agent_eval.storage.database import _DEFAULT_SQLITE_PATH

    url = (
        os.getenv("ARGUS_AUTH_DATABASE_URL")
        or target_url
        or os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH)
    )
    service = session_service(url)
    try:
        with authorized_transaction(
            service.factory, service.context, "cli_administration", operator=True
        ):
            pass
    except SessionAccessDenied:
        raise click.ClickException("Session access not authorized") from None


def authorize_artifact(path):
    """Tenant files require a scoped root; unscoped legacy artifacts require an operator."""
    root = Path(os.getenv("ARGUS_ARTIFACT_ROOT", "artifacts")).resolve()
    target = Path(path).resolve()
    ctx = click.get_current_context(silent=True)
    options = (ctx.find_root().obj or {}) if ctx else {}
    if (
        explicit_local_mode()
        and not os.getenv("ARGUS_API_KEY")
        and not options.get("credential_file")
    ):
        if options.get("tenant_id") not in {None, "default_tenant"}:
            raise click.ClickException("Session access not authorized")
        tenant_root = root / "tenants"
        if target.is_relative_to(root) and (
            not target.is_relative_to(tenant_root)
            or target.is_relative_to(tenant_root / "default_tenant")
        ):
            # A local directory read must not include other tenants through its
            # descendants or symlinks, even when its own root is unscoped.
            if target.is_dir():
                for child in target.rglob("*"):
                    resolved = child.resolve()
                    if not resolved.is_relative_to(root) or (
                        resolved.is_relative_to(tenant_root)
                        and not resolved.is_relative_to(tenant_root / "default_tenant")
                    ):
                        raise click.ClickException("Session access not authorized")
            SecurityAuditLogger().log_event(
                "ARTIFACT_ACCESSED",
                "cli_artifact_access",
                "SUCCESS",
                tenant_id="default_tenant",
                principal_id="local-development",
            )
            return
        raise click.ClickException("Session access not authorized")
    from agent_eval.storage.database import _DEFAULT_SQLITE_PATH

    service = session_service(os.getenv("ARGUS_DATABASE_URL", _DEFAULT_SQLITE_PATH))
    try:
        from agent_eval.domain.identifiers import is_safe_identifier

        if not is_safe_identifier(service.context.principal.tenant_id):
            raise SessionAccessDenied()
        scoped = root / "tenants" / service.context.principal.tenant_id
        with authorized_transaction(
            service.factory,
            service.context,
            "cli_artifact_access",
            operator=not target.is_relative_to(scoped),
        ):
            if target.is_relative_to(scoped) and target.is_dir():
                for child in target.rglob("*"):
                    if child.is_symlink() and not child.resolve().is_relative_to(
                        scoped
                    ):
                        raise SessionAccessDenied()
    except SessionAccessDenied:
        raise click.ClickException("Session access not authorized") from None


# Explicit policy for the 43 audited commands. Session policies live at the
# repository boundary; file commands are checked before their callbacks read.
OPERATOR_COMMANDS = {
    "db init",
    "db status",
    "db reset",
    "worker start",
    "worker status",
    "worker stop",
}
EXPERIMENT_COMMANDS = {
    "experiment status",
    "experiment inspect",
    "experiment validate-results",
    "experiment export",
    "experiment final",
    "experiment resume",
    "experiment replay",
    "metrics recompute",
    "analyze",
    "report generate",
}
ARTIFACT_COMMANDS = {
    "view": "run_dir",
    "site": "experiment_dir",
    "security verify-integrity": "artifact_dir",
}


def install_cli_authorization(root):
    """Apply the registered command policy, including mounted command groups."""
    from agent_eval.probes.persistence import ResumeAuthorizationError

    def install(group, prefix=""):
        for name, command in group.commands.items():
            path = (prefix + " " + name).strip()
            if isinstance(command, click.Group):
                install(command, path)
                continue
            callback = command.callback

            @wraps(callback)
            def guarded(*args, _path=path, _callback=callback, **kwargs):
                try:
                    if _path in OPERATOR_COMMANDS:
                        require_operator(
                            kwargs.get("url") or kwargs.get("database_url")
                        )
                    elif _path in EXPERIMENT_COMMANDS or _path == "audit inspect":
                        identifier = kwargs.get("experiment_id") or kwargs.get(
                            "experiment"
                        )
                        from agent_eval.domain.identifiers import is_safe_identifier

                        if _path == "experiment replay" and (
                            Path(identifier).exists()
                            or not is_safe_identifier(identifier)
                        ):
                            target = Path(identifier)
                        else:
                            if not is_safe_identifier(identifier):
                                raise SessionAccessDenied()
                            target = Path("artifacts/experiments") / identifier
                        authorize_artifact(target)
                    elif _path in ARTIFACT_COMMANDS:
                        authorize_artifact(kwargs[ARTIFACT_COMMANDS[_path]])
                        if _path == "site":
                            # The site also embeds this unscoped research dataset.
                            authorize_artifact(
                                "artifacts/experiments/EXP005_VULN_SIM_CONFIRMATORY/results.json"
                            )
                        if _path == "security verify-integrity" and kwargs.get(
                            "manifest"
                        ):
                            authorize_artifact(kwargs["manifest"])
                    return _callback(*args, **kwargs)
                except (SessionAccessDenied, ResumeAuthorizationError):
                    raise click.ClickException(
                        "Session access not authorized"
                    ) from None

            command.callback = guarded

    install(root)
