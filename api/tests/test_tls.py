"""Hybrid post-quantum key exchange (X25519MLKEM768) on calls to the model providers.

The handshakes run in memory against a throwaway server, so nothing leaves the machine."""

from __future__ import annotations

import logging
import ssl
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cfo.api import tls
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HYBRID, X25519 = 0x11EC, 0x001D


@pytest.fixture(autouse=True)
def _no_curve_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SSL_ECDH_CURVE", raising=False)


@pytest.fixture
def cert(tmp_path: Path) -> Path:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "model.test")])
    now = datetime.now(UTC)
    signed = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("model.test")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    path = tmp_path / "server.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + signed.public_bytes(serialization.Encoding.PEM)
    )
    return path


def negotiated_group(client_ctx: ssl.SSLContext, cert: Path, server_curve: str | None) -> int:
    """Complete a handshake and return the key-exchange group the server chose."""
    client_ctx.load_verify_locations(cert)
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(cert)
    if server_curve:
        server_ctx.set_ecdh_curve(server_curve)
    to_server, to_client = ssl.MemoryBIO(), ssl.MemoryBIO()
    client = client_ctx.wrap_bio(to_client, to_server, server_hostname="model.test")
    server = server_ctx.wrap_bio(to_server, to_client, server_side=True)
    with pytest.raises(ssl.SSLWantReadError):
        client.do_handshake()
    with pytest.raises(ssl.SSLWantReadError):
        server.do_handshake()
    reply = to_client.read()
    to_client.write(reply)
    client.do_handshake()
    server.do_handshake()
    assert client.version() == "TLSv1.3"
    return int.from_bytes(tls.hello_extensions(reply)[tls.KEY_SHARE][:2], "big")


def test_a_modern_peer_negotiates_the_hybrid_group(cert: Path) -> None:
    assert negotiated_group(tls.model_context(), cert, None) == HYBRID


def test_a_classical_peer_still_connects(cert: Path) -> None:
    assert negotiated_group(tls.model_context(), cert, "X25519") == X25519


def test_this_runtime_offers_the_hybrid_group() -> None:
    assert tls.offers_hybrid(tls.model_context()), (
        f"{ssl.OPENSSL_VERSION} does not offer X25519MLKEM768; use the Python that uv installs"
    )


def test_the_curve_override_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SSL_ECDH_CURVE", "X25519")
    assert not tls.offers_hybrid(tls.model_context())


def test_litellm_follows_the_same_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """The OpenAI chat path builds its own TLS settings, so check the real ones."""
    from litellm.llms.custom_httpx.http_handler import get_ssl_configuration

    ctx = get_ssl_configuration()
    assert isinstance(ctx, ssl.SSLContext) and tls.offers_hybrid(ctx)
    monkeypatch.setenv("SSL_ECDH_CURVE", "X25519")
    ctx = get_ssl_configuration()
    assert isinstance(ctx, ssl.SSLContext) and not tls.offers_hybrid(ctx)


def test_startup_warns_only_when_hybrid_is_lost(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="cfo.api.tls"):
        tls.warn_if_classical()
        assert not caplog.records
        monkeypatch.setenv("SSL_ECDH_CURVE", "X25519")
        tls.warn_if_classical()
    assert "SSL_ECDH_CURVE" in caplog.text


def test_an_unknown_curve_name_does_not_stop_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SSL_ECDH_CURVE", "not-a-curve")
    tls.warn_if_classical()  # LiteLLM ignores a bad name too, and keeps the defaults
    assert tls.offers_hybrid(tls.model_context())
