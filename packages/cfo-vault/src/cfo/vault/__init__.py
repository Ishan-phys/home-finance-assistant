"""Encryption at rest for the one thing the ledger keeps in the clear nowhere else: the original,
unredacted narration of a statement row. Nothing but this module knows the cipher."""

from __future__ import annotations

import base64
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

log = logging.getLogger("cfo.vault")

_V2 = b"v2:"
_NONCE_BYTES = 12

__all__ = ["NarrationVault", "Vault", "generate_key", "load_vault"]


class Vault(Protocol):
    def seal(self, text: str) -> bytes: ...

    def open(self, blob: bytes) -> str | None:
        """The text, or None when this vault's key cannot open it (a lost or changed key)."""
        ...


def generate_key() -> str:
    return Fernet.generate_key().decode()


class NarrationVault:
    """Authenticated encryption with AES-256-GCM.

    Sealed text is `v2:`, a 12-byte random nonce, then the ciphertext and tag. The name in front
    says how to open it, so a later cipher can be added without rewriting stored rows. Text with no
    name is from before v2 and is a Fernet token (AES-128); it still opens with the same key."""

    def __init__(self, key: str | bytes) -> None:
        try:
            self._fernet = Fernet(key)
            secret = base64.urlsafe_b64decode(key)
        except (ValueError, TypeError) as exc:
            raise ValueError(
                "the narration key is not valid; generate one with cfo.vault.generate_key()"
            ) from exc
        # A separate key for v2, so the two ciphers never share key bytes.
        self._aes = AESGCM(
            HKDF(hashes.SHA256(), length=32, salt=None, info=b"cfo-vault v2").derive(secret)
        )

    def seal(self, text: str) -> bytes:
        nonce = os.urandom(_NONCE_BYTES)
        return _V2 + nonce + self._aes.encrypt(nonce, text.encode(), _V2)

    def open(self, blob: bytes) -> str | None:
        blob = bytes(blob)
        try:
            if not blob.startswith(_V2):
                return self._fernet.decrypt(blob).decode()
            body = blob[len(_V2) :]
            return self._aes.decrypt(body[:_NONCE_BYTES], body[_NONCE_BYTES:], _V2).decode()
        except (InvalidToken, InvalidTag, ValueError):  # ValueError: a cut-off nonce
            return None


def load_vault(env: Mapping[str, str]) -> Vault | None:
    """The vault the environment asks for, or None (originals are then simply not kept).

    `NARRATION_KEY` is the key itself. `NARRATION_KEY_FILE` names a file holding it; the file is
    created, readable by the owner only, when it does not exist yet."""
    key = (env.get("NARRATION_KEY") or "").strip()
    if key:
        return NarrationVault(key)
    path = (env.get("NARRATION_KEY_FILE") or "").strip()
    if not path:
        return None
    file = Path(path)
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(generate_key())
        log.info("created a new narration key file")
    return NarrationVault(file.read_text().strip())
