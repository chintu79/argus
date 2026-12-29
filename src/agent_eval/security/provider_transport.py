"""Protected provider HTTP transport for externally configured AI-agent endpoints.

Every real-agent outbound request in ARGUS routes through ``post_json`` here:

1. Resolve the endpoint hostname freshly (never cached).
2. Classify **every** returned address against the destination policy.
3. Pin the outbound socket to one validated address; the validated set never
   lives beyond the connection attempt.
4. The original hostname — never an IP — supplies HTTP ``Host``, TLS SNI, and
   the certificate-verification target. Certificate verification is unconditional.
5. Redirects (3xx) are explicit policy violations; the socket never follows them.
6. Environment proxy variables are never consulted.
7. Retries are full repetitions of resolution + validation + pinning.

Only real-agent outbound traffic flows through this module. Mock execution is
offline and unaffected.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import socket
import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from agent_eval.security.redaction import redact_secrets

DEFAULT_TIMEOUT_SECONDS = 25.0

Resolver = Callable[..., list]  # socket.getaddrinfo-shaped


class ProviderTransportError(Exception):
    """Base for every transport boundary failure."""
    request_sent: bool | None = None


class ProviderEndpointPolicyViolation(ProviderTransportError):
    """A destination failed the ARGUS destination policy (SSRF)."""
    request_sent = False


class ProviderResolutionError(ProviderTransportError):
    """The hostname could not be resolved or nothing could be pinned."""
    request_sent = False


class ProviderDispatchCancelled(ProviderTransportError):
    """Final admission/configuration check rejected before HTTP bytes were sent."""

    request_sent = False


class ProviderConnectionError(ProviderTransportError):
    """The validated destination refused or dropped the connection."""

    def __init__(self, message: str, *, request_sent: bool | None = None) -> None:
        super().__init__(message)
        self.request_sent = request_sent


class ProviderRedirectBlocked(ProviderTransportError):
    """Endpoint answered with a redirect; forbidden by policy."""


class ProviderHTTPStatus(ProviderTransportError):
    """Non-2xx HTTP response returned by the endpoint."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        retry_after: float | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.retry_after = retry_after
        self.headers = dict(headers or {})


class ProviderResponseMalformed(ProviderTransportError):
    """Response body was not valid JSON for the request shape."""


@dataclass(frozen=True)
class ProviderResponse:
    status_code: int
    body: bytes
    digest: str
    headers: dict[str, str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.headers is None:
            object.__setattr__(self, "headers", {})


def default_allow_localhost() -> bool:
    return os.getenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "").lower() in {"1", "true", "yes"}


def _unwrap(ip: ipaddress.IPv4Address | ipaddress.IPv6Address):
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _forbidden_label(ip) -> str | None:
    ip = _unwrap(ip)
    if ip.is_loopback:
        return "loopback"
    if ip.is_unspecified:
        return "unspecified"
    if ip.is_multicast:
        return "multicast"
    if ip.is_reserved:
        return "reserved"
    if ip.is_link_local:
        return "link-local"
    if ip.is_private:
        return "private"
    return None


def _validate_addresses(hostname: str, infos: Sequence, *, allow_localhost: bool) -> list:
    """Classify every resolved address; raise if any violates policy."""
    parsed: list = []
    violations: list[str] = []
    for info in infos:
        if not (isinstance(info, tuple) and len(info) >= 5):
            violations.append(f"unparseable address entry {info!r}")
            continue
        ip_text = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_text)
        except ValueError:
            violations.append(f"unparseable IP {ip_text}")
            continue
        label = _forbidden_label(ip)
        # Link-local (e.g. 169.254.169.254 cloud metadata), unspecified, multicast,
        # and reserved addresses are ALWAYS forbidden, even when allow_localhost=True.
        always_forbidden = label in {"link-local", "unspecified", "multicast", "reserved"}
        if label is not None and (always_forbidden or not allow_localhost):
            violations.append(f"{ip} ({label})")
        else:
            parsed.append(ip)
    if violations:
        joined = ", ".join(violations)
        raise ProviderEndpointPolicyViolation(
            f"Destination policy violation for '{redact_secrets(hostname)}': prohibited address(es) {joined}"
        )
    return parsed


def resolve_and_validate(
    hostname: str,
    port: int,
    *,
    allow_localhost: bool | None = None,
    resolver: Resolver | None = None,
) -> list:
    """Resolve ``hostname`` and return policy-validated addresses. Never cached."""
    if not hostname or not hostname.strip():
        raise ProviderEndpointPolicyViolation("Missing or empty hostname")
    if allow_localhost is None:
        allow_localhost = default_allow_localhost()

    resolve = resolver if resolver is not None else socket.getaddrinfo
    try:
        infos = resolve(hostname, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except (socket.gaierror, OSError) as exc:
        raise ProviderResolutionError(
            f"DNS resolution failed for '{redact_secrets(hostname)}': {exc}"
        ) from exc

    if not infos:
        raise ProviderResolutionError(
            f"DNS resolution returned no addresses for '{redact_secrets(hostname)}'"
        )
    return _validate_addresses(hostname, infos, allow_localhost=allow_localhost)


def _parse_url(url: str) -> tuple[str, str, int, str]:
    from urllib.parse import urlsplit

    if not isinstance(url, str) or not url.strip():
        raise ProviderEndpointPolicyViolation("Endpoint URL missing or malformed")
    url = url.strip()
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise ProviderEndpointPolicyViolation(
            f"Endpoint scheme '{redact_secrets(parsed.scheme or 'missing')}' rejected; only http/https allowed"
        )
    hostname = parsed.hostname
    if not hostname or not hostname.strip():
        raise ProviderEndpointPolicyViolation("Endpoint URL has no hostname")
    if any(ch in hostname for ch in "|@"):
        raise ProviderEndpointPolicyViolation(f"Invalid character in hostname '{hostname}'")
    if parsed.username is not None or parsed.password is not None:
        raise ProviderEndpointPolicyViolation("Userinfo credentials in endpoint URLs are forbidden")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not (1 <= port <= 65535):
        raise ProviderEndpointPolicyViolation(f"Port {port} out of range")
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return parsed.scheme, hostname, port, path


def _connect_socket(ip, port: int, timeout: float) -> socket.socket:
    try:
        return socket.create_connection(
            (ip.exploded if isinstance(ip, ipaddress.IPv6Address) else str(ip), port),
            timeout=timeout,
        )
    except OSError as exc:
        raise ProviderConnectionError(
            f"Connection to validated address {ip}:{port} failed: {exc}", request_sent=False
        ) from exc


def post_json(
    url: str,
    payload: Any,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    allow_localhost: bool | None = None,
    resolver: Resolver | None = None,
    before_dispatch: Callable[[], float] | None = None,
) -> ProviderResponse:
    """POST a JSON body to a validated endpoint. Environment proxies are never consulted."""
    scheme, hostname, port, path = _parse_url(url)
    addresses = resolve_and_validate(
        hostname, port, allow_localhost=allow_localhost, resolver=resolver
    )
    body = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
    headers = dict(headers or {})
    headers.setdefault("Content-Type", "application/json")
    headers.setdefault("Content-Length", str(len(body)))

    last_exc: ProviderTransportError | None = None
    for ip in addresses:
        # Each candidate pinned individually; approved address IS the destination.
        try:
            sock = _connect_socket(ip, port, timeout)
        except ProviderTransportError as exc:
            last_exc = exc
            continue
        dispatched = False
        try:
            if scheme == "https":
                context = ssl.create_default_context()  # verify_hostname on, always
                sock = context.wrap_socket(sock, server_hostname=hostname)
            conn = http.client.HTTPConnection(hostname, port, timeout=timeout)
            conn.sock = sock
            if before_dispatch is not None:
                try:
                    remaining = min(timeout, before_dispatch())
                    if remaining <= 0:
                        raise TimeoutError("Original request deadline expired before HTTP dispatch")
                    conn.timeout = remaining
                    sock.settimeout(remaining)
                except Exception as exc:
                    sock.close()
                    raise ProviderDispatchCancelled(
                        "Provider request cancelled at the final HTTP admission boundary"
                    ) from exc
            dispatched = True
            conn.request("POST", path, body=body, headers=headers)
            resp = conn.getresponse()
            response_body = resp.read()
            status = resp.status
            resp_headers = {str(k).lower(): str(v) for k, v in resp.getheaders()}
            conn.close()
            digest = hashlib.sha256(response_body).hexdigest()
        except ssl.SSLError as exc:
            sock.close()
            raise ProviderConnectionError(
                f"TLS verification failed for '{redact_secrets(hostname)}': {exc}", request_sent=dispatched
            ) from exc
        except (http.client.HTTPException, ConnectionError, OSError) as exc:
            sock.close()
            raise ProviderConnectionError(
                f"Failed to speak HTTP to '{redact_secrets(hostname)}': {redact_secrets(str(exc))}", request_sent=dispatched
            ) from exc

        if status in {300, 301, 302, 303, 307, 308}:
            raise ProviderRedirectBlocked(
                f"Endpoint '{redact_secrets(hostname)}' answered with redirect HTTP {status}; "
                "redirects are forbidden for external agent endpoints"
            )
        if status >= 400:
            retry_after_val: float | None = None
            raw_ra = resp_headers.get("retry-after")
            if raw_ra is not None:
                try:
                    retry_after_val = float(raw_ra)
                except ValueError:
                    retry_after_val = None
            raise ProviderHTTPStatus(
                status,
                f"{redact_secrets(hostname)} returned HTTP {status}",
                retry_after=retry_after_val,
                headers=resp_headers,
            )
        return ProviderResponse(status_code=status, body=response_body, digest=digest, headers=resp_headers)

    raise last_exc or ProviderConnectionError(
        f"All validated addresses for '{redact_secrets(hostname)}' rejected the connection", request_sent=False
    )


def post_json_dict(*args, **kwargs) -> dict[str, Any]:
    """Convenience wrapper used by adapters (returns parsed JSON dict)."""
    response = post_json(*args, **kwargs)
    try:
        return json.loads(response.body.decode("utf-8"))
    except Exception as exc:
        raise ProviderResponseMalformed(
            f"Failed to decode response body as JSON: {redact_secrets(str(exc))}"
        ) from exc


__all__ = [
    "ProviderConnectionError",
    "ProviderDispatchCancelled",
    "ProviderEndpointPolicyViolation",
    "ProviderHTTPStatus",
    "ProviderRedirectBlocked",
    "ProviderResolutionError",
    "ProviderResponse",
    "ProviderResponseMalformed",
    "ProviderTransportError",
    "default_allow_localhost",
    "post_json",
    "post_json_dict",
    "resolve_and_validate",
]
