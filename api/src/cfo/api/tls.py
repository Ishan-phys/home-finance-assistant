"""Check that calls to the model providers offer post-quantum key exchange.

Traffic recorded today could be decrypted later by a quantum computer. The hybrid group
X25519MLKEM768 prevents that, and OpenSSL 3.5 and newer offer it by default. Two things can lose it
without any error: an older OpenSSL, and SSL_ECDH_CURVE, a LiteLLM setting that forces one curve.
Losing it is worth a warning and not a refusal: classical TLS 1.3 is still safe against today's
computers."""

from __future__ import annotations

import logging
import os
import ssl

log = logging.getLogger("cfo.api.tls")

X25519MLKEM768 = 0x11EC
SUPPORTED_GROUPS, KEY_SHARE = 10, 51  # TLS extension numbers


def hello_extensions(record: bytes) -> dict[int, bytes]:
    """The extensions of the ClientHello or ServerHello that starts `record`, by number."""
    is_client = record[5] == 1
    at = 5 + 4 + 2 + 32  # record header, handshake header, version, random
    at += 1 + record[at]  # session id
    if is_client:
        at += 2 + int.from_bytes(record[at : at + 2], "big")  # cipher suites
        at += 1 + record[at]  # compression methods
    else:
        at += 2 + 1  # the chosen cipher suite and compression method
    end = at + 2 + int.from_bytes(record[at : at + 2], "big")
    at += 2
    found: dict[int, bytes] = {}
    while at < end:
        kind = int.from_bytes(record[at : at + 2], "big")
        size = int.from_bytes(record[at + 2 : at + 4], "big")
        found[kind] = record[at + 4 : at + 4 + size]
        at += 4 + size
    return found


def offers_hybrid(ctx: ssl.SSLContext) -> bool:
    """Whether a client using `ctx` offers X25519MLKEM768. Python 3.13 cannot be asked for its
    groups, so this writes a ClientHello to memory and reads it back. Nothing is sent."""
    out = ssl.MemoryBIO()
    client = ctx.wrap_bio(ssl.MemoryBIO(), out, server_hostname="localhost")
    try:
        client.do_handshake()
    except ssl.SSLWantReadError:
        pass  # expected: the hello is written and no server answers
    groups = hello_extensions(out.read()).get(SUPPORTED_GROUPS, b"")[2:]  # after the list length
    return X25519MLKEM768 in {
        int.from_bytes(groups[i : i + 2], "big") for i in range(0, len(groups), 2)
    }


def model_context() -> ssl.SSLContext:
    """Default client TLS settings with SSL_ECDH_CURVE applied the way LiteLLM applies it."""
    ctx = ssl.create_default_context()
    if curve := os.environ.get("SSL_ECDH_CURVE"):
        try:
            ctx.set_ecdh_curve(curve)
        except ValueError:
            pass  # LiteLLM ignores an unknown name too
    return ctx


def warn_if_classical() -> None:
    if not offers_hybrid(model_context()):
        log.warning(
            "calls to the model provider may not use post-quantum key exchange (X25519MLKEM768): "
            "remove SSL_ECDH_CURVE if it is set, and use OpenSSL 3.5 or newer (this is %s)",
            ssl.OPENSSL_VERSION,
        )
