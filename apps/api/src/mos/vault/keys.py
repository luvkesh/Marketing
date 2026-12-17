"""Key rings: seal a secret under a fresh data key, and open it again.

``KmsKeyring`` asks AWS KMS for each data key (``GenerateDataKey``) and to unwrap it
(``Decrypt``). The encryption context names the organization and credential, so a
wrapped key copied to another row does not open, and CloudTrail records every unwrap with
the credential it was for. ``LocalKeyring`` mirrors that with a key from settings and is for
local development and CI only: building one in staging or production is refused.

The API process builds a sealer only (``build_sealer``); opening (``build_opener``) is for
the connector worker. IAM enforces the same split in AWS.
"""

import asyncio
import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

if TYPE_CHECKING:
    from mypy_boto3_kms import KMSClient

    from mos.core.config import Settings

Provider = Literal["aws_kms", "local"]
NONCE_BYTES = 12
_LOCAL_FALLBACK = b"local-and-ci-only-vault-key"
# KMS codes that mean "this key or context will never open it", as opposed to an outage.
_REFUSED = {
    "AccessDeniedException",
    "IncorrectKeyException",
    "InvalidCiphertextException",
    "KMSInvalidStateException",
    "NotFoundException",
    "DisabledException",
}


class VaultError(Exception):
    """``missing``: nothing is stored. ``refused``: the key ring will never open (or seal)
    this, so retrying is pointless. ``unavailable``: KMS could not be reached or throttled
    the call; retry later."""

    def __init__(self, kind: Literal["missing", "refused", "unavailable"], message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True, repr=False)
class Sealed:
    """A secret as stored: never holds the data key in the clear."""

    provider: Provider
    key_id: str
    wrapped_key: bytes
    nonce: bytes
    ciphertext: bytes

    def __repr__(self) -> str:
        return f"Sealed(provider={self.provider!r}, key_id={self.key_id!r})"


class Sealer(Protocol):
    provider: Provider

    async def seal(self, plaintext: bytes, context: Mapping[str, str], aad: bytes) -> Sealed: ...


class Opener(Protocol):
    async def open(self, sealed: Sealed, context: Mapping[str, str], aad: bytes) -> bytes: ...


def canonical(context: Mapping[str, str]) -> bytes:
    return json.dumps(dict(context), sort_keys=True, separators=(",", ":")).encode()


def _seal_with(data_key: bytes, plaintext: bytes, aad: bytes) -> tuple[bytes, bytes]:
    nonce = os.urandom(NONCE_BYTES)
    return nonce, AESGCM(data_key).encrypt(nonce, plaintext, aad)


def _open_with(data_key: bytes, sealed: Sealed, aad: bytes) -> bytes:
    try:
        return AESGCM(data_key).decrypt(sealed.nonce, sealed.ciphertext, aad)
    except InvalidTag:
        raise VaultError("refused", "the sealed secret does not match its record") from None


class KmsKeyring:
    provider: Provider = "aws_kms"

    def __init__(self, client: "KMSClient", key_id: str) -> None:
        self._client = client
        self._key_id = key_id

    async def seal(self, plaintext: bytes, context: Mapping[str, str], aad: bytes) -> Sealed:
        try:
            answer = await asyncio.to_thread(
                self._client.generate_data_key,
                KeyId=self._key_id,
                KeySpec="AES_256",
                EncryptionContext=dict(context),
            )
        except ClientError as exc:
            raise _kms_error(exc, "seal") from None
        except BotoCoreError:
            raise VaultError("unavailable", "the key service could not be reached") from None
        nonce, ciphertext = _seal_with(answer["Plaintext"], plaintext, aad)
        return Sealed("aws_kms", answer["KeyId"], answer["CiphertextBlob"], nonce, ciphertext)

    async def open(self, sealed: Sealed, context: Mapping[str, str], aad: bytes) -> bytes:
        if sealed.provider != "aws_kms":
            raise VaultError("refused", f"sealed by the {sealed.provider} key ring")
        try:
            answer = await asyncio.to_thread(
                self._client.decrypt,
                CiphertextBlob=sealed.wrapped_key,
                KeyId=sealed.key_id,
                EncryptionContext=dict(context),
            )
        except ClientError as exc:
            raise _kms_error(exc, "open") from None
        except BotoCoreError:
            raise VaultError("unavailable", "the key service could not be reached") from None
        return _open_with(answer["Plaintext"], sealed, aad)


def _kms_error(exc: ClientError, verb: str) -> VaultError:
    code = exc.response.get("Error", {}).get("Code", "")
    if code in _REFUSED:
        return VaultError("refused", f"the key service refused to {verb} ({code})")
    return VaultError("unavailable", f"the key service could not {verb} now ({code or 'error'})")


class LocalKeyring:
    """Wraps each data key with a key from settings. Local development and CI only."""

    provider: Provider = "local"

    def __init__(self, master_key: bytes) -> None:
        self._master = hashlib.sha256(master_key).digest()
        self.key_id = "local:" + hashlib.sha256(self._master).hexdigest()[:16]

    async def seal(self, plaintext: bytes, context: Mapping[str, str], aad: bytes) -> Sealed:
        data_key = AESGCM.generate_key(bit_length=256)
        wrap_nonce, wrapped = _seal_with(self._master, data_key, canonical(context))
        nonce, ciphertext = _seal_with(data_key, plaintext, aad)
        return Sealed("local", self.key_id, wrap_nonce + wrapped, nonce, ciphertext)

    async def open(self, sealed: Sealed, context: Mapping[str, str], aad: bytes) -> bytes:
        if sealed.provider != "local" or sealed.key_id != self.key_id:
            raise VaultError("refused", f"sealed by another key ring ({sealed.key_id})")
        wrap_nonce, wrapped = sealed.wrapped_key[:NONCE_BYTES], sealed.wrapped_key[NONCE_BYTES:]
        try:
            data_key = AESGCM(self._master).decrypt(wrap_nonce, wrapped, canonical(context))
        except InvalidTag:
            raise VaultError("refused", "the data key does not open in this context") from None
        return _open_with(data_key, sealed, aad)


def _keyring(settings: "Settings") -> KmsKeyring | LocalKeyring:
    hosted = settings.environment in {"staging", "production"}
    if settings.vault_provider == "aws_kms":
        if not settings.vault_kms_key_id:
            raise ValueError("MOS_VAULT_KMS_KEY_ID is required for the aws_kms vault")
        client = boto3.client("kms", region_name=settings.vault_kms_region)
        return KmsKeyring(client, settings.vault_kms_key_id)
    if hosted:
        raise ValueError("the local vault key ring is for local and CI only")
    secret = settings.vault_local_key
    return LocalKeyring(secret.get_secret_value().encode() if secret else _LOCAL_FALLBACK)


def build_sealer(settings: "Settings") -> Sealer:
    """For the API: stores credentials it receives (the sign-in callback) and never reads
    them back."""
    return _keyring(settings)


def build_opener(settings: "Settings") -> Opener:
    """For the connector worker only (Semgrep rule ``mos-vault-open-only-in-worker``)."""
    return _keyring(settings)


def build_secret_keyring(settings: "Settings") -> KmsKeyring | LocalKeyring:
    """For the API: seals and opens the keys we make ourselves (``mos.vault.secrets``,
    ADR-023). KMS lets the API unwrap only data keys whose encryption context names one of
    those purposes, never a platform sign-in's."""
    return _keyring(settings)
