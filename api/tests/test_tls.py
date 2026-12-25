"""Hybrid post-quantum key exchange (X25519MLKEM768) on calls to the model providers.

The handshakes run in memory against a throwaway server, so nothing leaves the machine."""

from __future__ import annotations

import logging
import ssl
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anthropic
import openai
import pytest
from cfo.api import tls
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HYBRID, X25519 = 0x11EC, 0x001D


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


@pytest.mark.parametrize("sdk", [openai.AsyncOpenAI, openai.OpenAI, anthropic.AsyncAnthropic])
def test_the_provider_sdks_offer_it_with_their_own_settings(sdk: Any) -> None:
    """Each SDK builds its own TLS settings, so check the real ones."""
    ctx = sdk(api_key="sk-test")._client._transport._pool._ssl_context
    assert tls.offers_hybrid(ctx)
    old = [c["name"] for c in ctx.get_ciphers() if c["protocol"] != "TLSv1.3"]
    assert all(name.startswith(("ECDHE-", "DHE-")) for name in old)  # forward secrecy


def test_startup_warns_only_when_hybrid_is_lost(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    classical = ssl.create_default_context()
    classical.set_ecdh_curve("X25519")
    with caplog.at_level(logging.WARNING, logger="cfo.api.tls"):
        tls.warn_if_classical()
        assert not caplog.records
        monkeypatch.setattr(tls, "model_context", lambda: classical)
        tls.warn_if_classical()
    assert "X25519MLKEM768" in caplog.text
