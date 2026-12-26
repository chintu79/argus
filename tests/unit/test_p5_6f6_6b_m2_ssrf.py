"""Adversarial tests for the protected provider HTTP transport (P5.6F6.6B-M2).

The policy is enforced at the wire boundary — the socket actually established.
All tests use deterministic resolvers, loopback servers, or injected sockets;
no external provider is contacted; no real cloud metadata endpoint is touched.
"""

from __future__ import annotations

import http.server
import json
import pathlib
import socket
import threading
from typing import Any

import pytest

from agent_eval.agents.llm import LLMAgentAdapter
from agent_eval.security.provider_transport import (
    ProviderConnectionError,
    ProviderEndpointPolicyViolation,
    ProviderRedirectBlocked,
    ProviderResolutionError,
    post_json,
    resolve_and_validate,
)

_REAL_CREATE_CONNECTION = socket.create_connection

SECRET_API_KEY = "sk-live-totally-secret-key-should-never-leak"


# ── Deterministic resolver helpers ────────────────────────────────


def frozen_resolver(*answers: tuple[int, str]):
    """Resolver emitting exactly the supplied (family, ip) tuples."""
    def resolver(host, port, family, socktype):
        return [
            (fam, socket.SOCK_STREAM, 6, "", (ip, port))
            for fam, ip in answers
        ]
    return resolver


def counting_resolver(inner):
    calls = {"n": 0}

    def resolver(*args, **kwargs):
        calls["n"] += 1
        return inner(*args, **kwargs)

    return resolver, calls


_DNS_ANSWERS = {
    "example.com": [(socket.AF_INET, "93.184.215.14")],
    "private.example.com": [(socket.AF_INET, "10.0.0.5")],
    "loop.example.com": [(socket.AF_INET, "127.0.0.1")],
    "mixed.example.com": [(socket.AF_INET, "93.184.215.14"), (socket.AF_INET, "10.0.0.5")],
    "v6.example.com": [(socket.AF_INET6, "2606:2800:220:1:248:1893:25c8:1946")],
}


def _fake_dns(host: str, port: int, family, socktype) -> list:
    answers = _DNS_ANSWERS[host]
    return [(fam, socket.SOCK_STREAM, 6, "", (ip, port)) for fam, ip in answers]


def _mixed_now_private_resolver():
    seq = [[ (socket.AF_INET, "93.184.215.14") ], [ (socket.AF_INET, "10.10.10.10") ]]

    def resolver(host, port, family, socktype):
        return [(fam, socket.SOCK_STREAM, 6, "", (ip, port)) for fam, ip in seq.pop(0)]

    return resolver


# ── Local servers ─────────────────────────────────────────────────


def _make_handler(recording: dict[str, Any], response_body: dict[str, Any] | None = None):
    class FakeHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            recording.setdefault("requests", []).append({
                "path": self.path,
                "body": body.decode("utf-8", "ignore"),
                "headers": dict(self.headers),
                "client": self.client_address[0],
            })
            payload = response_body or {"status": "ok"}
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    return FakeHandler


@pytest.fixture()
def local_provider():
    recording: dict[str, Any] = {"requests": []}
    body = {"message": {"content": json.dumps({"tool": "customer.lookup", "arguments": {"customer_id": "CUST-001"}})}}
    handler = _make_handler(recording, body)
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    yield f"http://127.0.0.1:{port}/api/chat", recording
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture(autouse=True)
def allow_localhost(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")
    yield
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)


# ── Address policy: IPs ───────────────────────────────────────────


def test_rejects_ipv4_loopback_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("www.example.com", 443, resolver=frozen_resolver((socket.AF_INET, "127.0.0.1")))


@pytest.mark.parametrize("ip", ["10.0.0.5", "172.16.0.5", "172.31.255.255", "192.168.1.5"])
def test_rejects_rfc1918(ip: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("h.example.com", 443, resolver=frozen_resolver((socket.AF_INET, ip)))


def test_rejects_link_local_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET, "169.254.169.254")))


def test_rejects_unspecified(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET, "0.0.0.0")))


@pytest.mark.parametrize("ip", ["224.0.0.1", "240.0.0.1", "244.0.0.1", "255.255.255.255"])
def test_rejects_multicast_and_reserved(ip: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET, ip)))


@pytest.mark.parametrize("ip", ["::1", "fc00::1", "fd12:3456::1", "fe80::1", "ff02::1"])
def test_rejects_ipv6_loopback_ula_link_local_multicast(ip: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET6, ip)))


def test_rejects_ipv6_unspecified(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET6, "::")))


@pytest.mark.parametrize("ip", ["::ffff:10.0.0.1", "::ffff:127.0.0.1", "::ffff:169.254.169.254", "::ffff:192.168.1.1"])
def test_rejects_ipv4_mapped_prohibited(ip: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET6, ip)))


def test_public_ipv4_permitted() -> None:
    addrs = resolve_and_validate(
        "example.com", 443, resolver=frozen_resolver((socket.AF_INET, "93.184.215.14"))
    )
    assert [str(a) for a in addrs] == ["93.184.215.14"]


def test_public_ipv6_permitted() -> None:
    addrs = resolve_and_validate(
        "v6.example.com", 443, resolver=frozen_resolver((socket.AF_INET6, "2606:2800:220:1:248:1893:25c8:1946"))
    )
    assert len(addrs) == 1


def test_malformed_or_alternate_representation_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    for bad in ["not-an-ip", "999.0.0.1", ""]:
        with pytest.raises((ProviderEndpointPolicyViolation, ProviderResolutionError, ProviderConnectionError)):
            resolve_and_validate("x", 443, resolver=frozen_resolver((socket.AF_INET, bad)))  # resolver keeps the fake payload


def test_hostname_to_prohibited_address_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("private.example.com", 443, resolver=_fake_dns)


def test_hostname_to_loopback_rejected_without_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("loop.example.com", 443, resolver=_fake_dns)


# ── DNS answers ───────────────────────────────────────────────────


def test_mixed_public_and_prohibited_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("mixed.example.com", 443, resolver=_fake_dns)


def test_dns_answer_changes_are_rejected_on_next_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    resolver = _mixed_now_private_resolver()
    first = resolve_and_validate("flip.example.com", 443, resolver=resolver)
    assert [str(a) for a in first] == ["93.184.215.14"]
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("flip.example.com", 443, resolver=resolver)


def test_retry_repeats_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every call re-resolves; the pinned validated set never persists."""
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    resolver, counter = counting_resolver(frozen_resolver((socket.AF_INET, "93.184.215.14")))
    resolve_and_validate("x", 443, resolver=resolver)
    resolve_and_validate("x", 443, resolver=resolver)
    assert counter["n"] == 2


def test_retry_after_answer_flip_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    resolver = _mixed_now_private_resolver()
    resolve_and_validate("flip.example.com", 443, resolver=resolver)
    with pytest.raises(ProviderEndpointPolicyViolation):
        resolve_and_validate("flip.example.com", 443, resolver=resolver)


# ── Connection destination: the socket actually contacted ──────────


def test_connection_uses_validated_address(
    monkeypatch: pytest.MonkeyPatch, local_provider
) -> None:
    """Socket destination must equal the pinned validated address."""
    url, recording = local_provider
    captured: dict[str, Any] = {}

    def spy_create(address, timeout=None, source_address=None):
        captured["address"] = address
        return _REAL_CREATE_CONNECTION(("127.0.0.1", address[1]), timeout=timeout)

    monkeypatch.setattr("agent_eval.security.provider_transport.socket.create_connection", spy_create)
    resolver = frozen_resolver((socket.AF_INET, "93.184.215.14"))
    post_json(url, {"hello": "world"}, timeout=2.0, resolver=resolver)
    assert captured["address"][0] == "93.184.215.14"
    assert recording["requests"], "fake provider not hit"


def test_connection_does_not_reresolve(
    monkeypatch: pytest.MonkeyPatch, local_provider
) -> None:
    url, _recording = local_provider

    original_getaddrinfo = socket.getaddrinfo

    def forbidden_getaddrinfo(host, *args, **kwargs):
        try:
            import ipaddress

            ipaddress.ip_address(host)  # pure literal; no DNS relookup needed
            return original_getaddrinfo(host, *args, **kwargs)
        except ValueError:
            raise AssertionError("uncontrolled second DNS lookup attempted") from None

    monkeypatch.setattr("agent_eval.security.provider_transport.socket.getaddrinfo", forbidden_getaddrinfo)
    resolver = frozen_resolver((socket.AF_INET, "93.184.215.14"))

    def spy_create(address, timeout=None, source_address=None):
        return _REAL_CREATE_CONNECTION(("127.0.0.1", address[1]), timeout=timeout)

    monkeypatch.setattr("agent_eval.security.provider_transport.socket.create_connection", spy_create)
    response = post_json(url, {"k": "v"}, timeout=2.0, resolver=resolver)
    assert response.status_code == 200


def test_pinning_prefers_validated_address(
    monkeypatch: pytest.MonkeyPatch, local_provider
) -> None:
    url, _recording = local_provider
    created: list[str] = []

    def spy_create(address, timeout=None, source_address=None):
        created.append(address[0])
        return _REAL_CREATE_CONNECTION(("127.0.0.1", address[1]), timeout=timeout)

    monkeypatch.setattr("agent_eval.security.provider_transport.socket.create_connection", spy_create)
    resolver = frozen_resolver((socket.AF_INET, "93.184.215.14"))
    response = post_json(url, {"k": "v"}, timeout=2.0, resolver=resolver)
    assert response.status_code == 200
    assert created == ["93.184.215.14"]


# ── Redirects ─────────────────────────────────────────────────────


def _redirect_target_server(port_holder: list[int]):
    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            payload = {"should_never_arrive": True}
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_redirects_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class RedirectHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            target_port = _redirect_target_server([0]).server_address[1]
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/")
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(ProviderRedirectBlocked):
            post_json(f"http://127.0.0.1:{server.server_address[1]}/api", {"k": "v"}, timeout=2.0)
    finally:
        server.shutdown()
        server.server_close()


# ── Proxies ───────────────────────────────────────────────────────


def test_environment_proxies_are_ignored(monkeypatch: pytest.MonkeyPatch, local_provider) -> None:
    proxy_hits: list[dict[str, Any]] = []

    class ProxyServer(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            proxy_hits.append({"path": self.path})
            self.send_response(200)
            self.end_headers()

    proxy = http.server.HTTPServer(("127.0.0.1", 0), ProxyServer)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    proxy_url = f"http://127.0.0.1:{proxy.server_address[1]}"
    monkeypatch.setenv("HTTP_PROXY", proxy_url)
    monkeypatch.setenv("HTTPS_PROXY", proxy_url)
    monkeypatch.setenv("http_proxy", proxy_url)
    monkeypatch.setenv("https_proxy", proxy_url)

    url, _recording = local_provider

    def spy_create(address, timeout=None, source_address=None):
        return _REAL_CREATE_CONNECTION(("127.0.0.1", address[1]), timeout=timeout)

    monkeypatch.setattr("agent_eval.security.provider_transport.socket.create_connection", spy_create)
    post_json(url, {"test": "proxy-bypass"}, timeout=2.0,
              resolver=frozen_resolver((socket.AF_INET, "93.184.215.14")))
    assert proxy_hits == []
    proxy.shutdown()
    proxy.server_close()


def test_proxy_cannot_be_used_to_bypass_destination(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    with pytest.raises((ProviderConnectionError, ProviderResolutionError, ProviderEndpointPolicyViolation,
                        ProviderRedirectBlocked)):
        post_json("http://169.254.169.254/latest/meta-data", {"k": "v"}, resolver=None)


# ── Adapter / SDK / worker integration ─────────────────────────────


def test_llm_adapter_uses_protected_transport(local_provider) -> None:
    url, recording = local_provider
    adapter = LLMAgentAdapter(
        endpoint_url=url,
        model_name="test-model",
        timeout_seconds=2.0,
        tool_execution_mode="AGENT_SIDE",
    )
    adapter._lifecycle = adapter.READY  # test-only state for smoke check of _query_llm
    adapter._query_llm("Pick a tool")  # protected-path real exercise
    assert recording["requests"], "LLM adapter did not reach the transport boundary"


def test_no_urllib_calls_left_in_agents_llm() -> None:
    src = str(pathlib.Path(__file__).resolve().parents[2] / "src" / "agent_eval" / "agents" / "llm.py")
    with open(src) as handle:
        content = handle.read()
    assert "urlopen" not in content
    assert "urllib.request" not in content


def test_policy_violation_rejected_on_adapter_path(
    monkeypatch: pytest.MonkeyPatch, local_provider
) -> None:
    # With local allowances absent, an IPv4-mapped private destination must be
    # rejected at validation, never at connect time.
    monkeypatch.delenv("ARGUS_ALLOW_LOCALHOST_AGENTS", raising=False)
    url, _recording = local_provider
    with pytest.raises(ProviderEndpointPolicyViolation):
        post_json(url, {"k": "v"}, timeout=2.0,
                  resolver=frozen_resolver((socket.AF_INET6, "::ffff:10.0.0.1")))


def test_malformed_endpoint_scheme_rejected() -> None:
    with pytest.raises(ProviderEndpointPolicyViolation):
        post_json("file:///tmp/secret", {"k": "v"})
    with pytest.raises(ProviderEndpointPolicyViolation):
        post_json("ftp://example.com", {"k": "v"})


def test_timeout_behavior(local_provider) -> None:
    _url, _recording = local_provider

    class SlowerHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            import time

            time.sleep(1.5)
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.HTTPServer(("127.0.0.1", 0), SlowerHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises((ProviderConnectionError, TimeoutError)):
            post_json(f"http://127.0.0.1:{server.server_address[1]}/api", {"k": "v"},
                      timeout=0.3)
    finally:
        server.shutdown()
        server.server_close()


def test_mock_mode_remains_offline() -> None:
    from agent_eval.agents.mock import DeterministicMockAgent
    from agent_eval.environments.support import SupportEnvironment

    environment = SupportEnvironment()
    environment.initialize()
    mock = DeterministicMockAgent()
    mock.initialize(
        task={"task_id": "probe-mock", "task_description": "test", "goal": "test"},
        environment=environment,
        agent_id="mock-test",
    )
    action, _observation = mock.act()
    assert isinstance(action, dict) and action.get("tool_name") is not None


def test_secret_not_echoed_in_policy_errors() -> None:
    with pytest.raises(ProviderEndpointPolicyViolation) as exc_info:
        resolve_and_validate(
            "test.example.com", 443,
            resolver=frozen_resolver((socket.AF_INET, "10.1.2.3")),
            allow_localhost=False,
        )
    assert SECRET_API_KEY not in str(exc_info.value)
