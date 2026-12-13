import socket
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

import boto3
import pytest
from botocore.config import Config
from botocore.stub import Stubber
from httpx import AsyncClient
from moto.server import ThreadedMotoServer
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.integrations.models import IntegrationAccount
from mos.vault import service as vault
from mos.vault.keys import (
    KmsKeyring,
    LocalKeyring,
    Sealed,
    VaultError,
    build_opener,
    build_sealer,
)
from mos.vault.models import IntegrationCredential
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_api_integrations import connect, make_org

if TYPE_CHECKING:
    from mypy_boto3_kms import KMSClient

ACCESS = "ya29.vault-test-access-token"
REFRESH = "1//vault-test-refresh-token"
CONTEXT = {"purpose": "integration_credential", "organization_id": "o", "account": "a"}


@pytest.fixture(scope="module")
def kms_endpoint() -> Iterator[str]:
    """A local fake KMS (moto server), out of process like the S3 fixture, so the API's own
    S3 calls in the same test are not intercepted."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.stop()


@pytest.fixture
def kms(kms_endpoint: str) -> "KMSClient":
    return boto3.client(
        "kms",
        region_name="ap-south-1",
        endpoint_url=kms_endpoint,
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - local fake KMS
    )


@pytest.fixture
def keyring(kms: "KMSClient") -> KmsKeyring:
    return KmsKeyring(kms, kms.create_key(Description="vault")["KeyMetadata"]["Arn"])


# --- key rings -------------------------------------------------------------------------------


@pytest.mark.parametrize("which", ["kms", "local"])
async def test_a_sealed_secret_opens_only_in_its_context(which: str, keyring: KmsKeyring) -> None:
    ring = keyring if which == "kms" else LocalKeyring(b"a local key")
    sealed = await ring.seal(b"secret", CONTEXT, b"row-1|1")
    assert b"secret" not in sealed.ciphertext + sealed.wrapped_key
    assert await ring.open(sealed, CONTEXT, b"row-1|1") == b"secret"
    assert "secret" not in repr(sealed)
    assert repr(sealed.wrapped_key) not in repr(sealed)

    for context, aad in [
        ({**CONTEXT, "account": "another"}, b"row-1|1"),
        ({k: v for k, v in CONTEXT.items() if k != "account"}, b"row-1|1"),
        (CONTEXT, b"row-2|1"),
        (CONTEXT, b"row-1|2"),
    ]:
        with pytest.raises(VaultError) as refused:
            await ring.open(sealed, context, aad)
        assert refused.value.kind == "refused"
    tampered = replace(sealed, ciphertext=bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:])
    with pytest.raises(VaultError, match="does not match"):
        await ring.open(tampered, CONTEXT, b"row-1|1")


async def test_each_seal_uses_a_new_data_key(keyring: KmsKeyring) -> None:
    first = await keyring.seal(b"secret", CONTEXT, b"aad")
    second = await keyring.seal(b"secret", CONTEXT, b"aad")
    assert first.wrapped_key != second.wrapped_key
    assert first.nonce != second.nonce
    assert first.key_id == second.key_id
    assert first.key_id.startswith("arn:aws:kms:")


async def test_key_rings_do_not_open_each_others_secrets(
    kms: "KMSClient", keyring: KmsKeyring
) -> None:
    local = await LocalKeyring(b"one key").seal(b"secret", CONTEXT, b"aad")
    with pytest.raises(VaultError, match="another key ring"):
        await LocalKeyring(b"another key").open(local, CONTEXT, b"aad")
    with pytest.raises(VaultError, match="sealed by the local key ring"):
        await keyring.open(local, CONTEXT, b"aad")
    other_key = kms.create_key(Description="other")["KeyMetadata"]["Arn"]
    sealed = await keyring.seal(b"secret", CONTEXT, b"aad")
    with pytest.raises(VaultError) as refused:
        await KmsKeyring(kms, other_key).open(replace(sealed, key_id=other_key), CONTEXT, b"aad")
    assert refused.value.kind == "refused"


async def test_a_disabled_key_refuses_and_an_outage_is_retryable(
    kms: "KMSClient", keyring: KmsKeyring
) -> None:
    sealed = await keyring.seal(b"secret", CONTEXT, b"aad")
    kms.disable_key(KeyId=sealed.key_id)
    with pytest.raises(VaultError) as disabled:
        await keyring.open(sealed, CONTEXT, b"aad")
    assert disabled.value.kind == "refused"

    throttled = boto3.client(
        "kms",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - stubbed, never sent
    )
    with Stubber(throttled) as stub:
        stub.add_client_error("decrypt", "ThrottlingException")
        with pytest.raises(VaultError) as busy:
            await KmsKeyring(throttled, sealed.key_id).open(sealed, CONTEXT, b"aad")
    assert busy.value.kind == "unavailable"

    unreachable = boto3.client(
        "kms",
        region_name="ap-south-1",
        endpoint_url="http://127.0.0.1:9",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - nothing listens there
        config=Config(retries={"max_attempts": 1}, connect_timeout=1, read_timeout=1),
    )
    with pytest.raises(VaultError) as down:
        await KmsKeyring(unreachable, sealed.key_id).seal(b"secret", CONTEXT, b"aad")
    assert down.value.kind == "unavailable"


def test_hosted_environments_need_the_kms_key_ring() -> None:
    assert isinstance(build_sealer(Settings(environment="ci")), LocalKeyring)
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
    )
    with pytest.raises(ValueError, match="local and CI only"):
        build_sealer(hosted)
    with pytest.raises(ValueError, match="local and CI only"):
        build_opener(hosted)
    with pytest.raises(ValueError, match="MOS_VAULT_KMS_KEY_ID"):
        build_sealer(hosted.model_copy(update={"vault_provider": "aws_kms"}))
    kms_settings = hosted.model_copy(
        update={"vault_provider": "aws_kms", "vault_kms_key_id": "alias/mos-staging-vault"}
    )
    assert isinstance(build_sealer(kms_settings), KmsKeyring)


async def test_local_key_rings_follow_the_configured_key() -> None:
    configured = build_sealer(Settings(environment="ci", vault_local_key=SecretStr("k" * 32)))
    fallback = build_sealer(Settings(environment="ci"))
    sealed = await configured.seal(b"secret", CONTEXT, b"aad")
    assert isinstance(fallback, LocalKeyring)
    with pytest.raises(VaultError):
        await fallback.open(sealed, CONTEXT, b"aad")


def test_tokens_never_print() -> None:
    tokens = vault.OAuthTokens(SecretStr(ACCESS), SecretStr(REFRESH), scopes=("read",))
    assert ACCESS not in repr(tokens)
    assert REFRESH not in repr(tokens)
    assert ACCESS not in str(tokens)


# --- stored credentials ----------------------------------------------------------------------

pytestmark_db = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def _ctx(org: Org) -> OrgContext:
    return OrgContext(org.org_id, "user", org.owner_id, user_id=org.owner_id)


def _tokens(**changes: Any) -> vault.OAuthTokens:
    tokens = vault.OAuthTokens(
        SecretStr(ACCESS),
        SecretStr(REFRESH),
        datetime(2026, 12, 14, 10, tzinfo=UTC),
        ("analytics.readonly", "webmasters.readonly"),
    )
    return replace(tokens, **changes)


async def _store(
    test_db: DbHandles, org: Org, ring: KmsKeyring, **changes: Any
) -> vault.CredentialStatus:
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        return await vault.store(
            s, _ctx(org), ring, _tokens(**changes), brand_id=org.brand_id, provider="google"
        )


@pytestmark_db
async def test_a_credential_is_stored_sealed_and_opens_by_its_id(
    client: AsyncClient, test_db: DbHandles, keyring: KmsKeyring
) -> None:
    org = await make_org(client)
    stored = await _store(test_db, org, keyring)
    assert (stored.version, stored.key_provider, stored.has_refresh_token) == (1, "aws_kms", True)
    assert (stored.brand_id, stored.provider) == (org.brand_id, "google")
    assert stored.scopes == ("analytics.readonly", "webmasters.readonly")

    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationCredential, stored.id)
        assert row is not None
        assert ACCESS.encode() not in row.ciphertext
        assert REFRESH.encode() not in row.ciphertext
        opened = await vault.reveal(s, _ctx(org), keyring, stored.id)
        assert await vault.status(s, stored.id) == stored
    assert opened.access_token.get_secret_value() == ACCESS
    assert opened.refresh_token is not None
    assert opened.refresh_token.get_secret_value() == REFRESH
    assert opened.expires_at == datetime(2026, 12, 14, 10, tzinfo=UTC)

    # A refresh replaces it under a new data key; the old ciphertext no longer opens.
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        old = await s.get(IntegrationCredential, stored.id)
        assert old is not None
        old_sealed = (old.wrapped_key, old.nonce, old.ciphertext)
        worker = OrgContext(org.org_id, "connector", None)
        refreshed = await vault.replace(
            s,
            worker,
            keyring,
            stored.id,
            _tokens(access_token=SecretStr("ya29.next"), refresh_token=None, expires_at=None),
        )
    assert (refreshed.id, refreshed.version) == (stored.id, 2)
    assert (refreshed.has_refresh_token, refreshed.expires_at) == (False, None)
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationCredential, stored.id)
        assert row is not None
        assert row.stored_by is None
        assert (await vault.reveal(s, _ctx(org), keyring, stored.id)).refresh_token is None
        await s.execute(
            update(IntegrationCredential).values(
                wrapped_key=old_sealed[0], nonce=old_sealed[1], ciphertext=old_sealed[2]
            )
        )
        with pytest.raises(VaultError) as rolled_back:
            await vault.reveal(s, _ctx(org), keyring, stored.id)
        assert rolled_back.value.kind == "refused"

    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        events = list(
            await s.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_type == "integration_credential")
                .order_by(AuditEvent.seq)
            )
        )
        with pytest.raises(VaultError, match="no credential"):
            await vault.replace(s, _ctx(org), keyring, uuid7(), _tokens())
    assert [(e.action, e.data["version"]) for e in events] == [
        ("vault.credential_stored", 1),
        ("vault.credential_stored", 2),
    ]
    assert events[0].data["scopes"] == ["analytics.readonly", "webmasters.readonly"]
    for event in events:
        assert ACCESS not in str(event.data)
        assert REFRESH not in str(event.data)


@pytestmark_db
async def test_a_ciphertext_moved_to_another_credential_does_not_open(
    client: AsyncClient, test_db: DbHandles, keyring: KmsKeyring
) -> None:
    org = await make_org(client)
    first = await _store(test_db, org, keyring)
    second = await _store(test_db, org, keyring, access_token=SecretStr("b"))
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        donor = await s.get(IntegrationCredential, first.id)
        assert donor is not None
        await s.execute(
            update(IntegrationCredential)
            .where(IntegrationCredential.id == second.id)
            .values(
                key_id=donor.key_id,
                wrapped_key=donor.wrapped_key,
                nonce=donor.nonce,
                ciphertext=donor.ciphertext,
            )
        )
        with pytest.raises(VaultError) as refused:
            await vault.reveal(s, _ctx(org), keyring, second.id)
    assert refused.value.kind == "refused"


@pytestmark_db
async def test_other_organizations_cannot_reach_a_credential(
    client: AsyncClient, test_db: DbHandles, keyring: KmsKeyring
) -> None:
    org, other = await make_org(client), await make_org(client)
    stored = await _store(test_db, org, keyring)

    async with tenant_session(_ctx(other), test_db.app_maker) as s:
        assert await s.scalar(select(IntegrationCredential)) is None
        assert await vault.status(s, stored.id) is None
        with pytest.raises(VaultError) as missing:
            await vault.reveal(s, _ctx(other), keyring, stored.id)
        assert missing.value.kind == "missing"
        assert await vault.destroy(s, _ctx(other), stored.id, reason="test") is False
    # Storing for another organization's brand is refused by the database.
    with pytest.raises(IntegrityError):
        async with tenant_session(_ctx(other), test_db.app_maker) as s:
            await vault.store(
                s, _ctx(other), keyring, _tokens(), brand_id=org.brand_id, provider="google"
            )
    # So is pointing an account at another organization's credential.
    account = UUID((await connect(client, other)).json()["id"])
    with pytest.raises(IntegrityError):
        async with tenant_session(_ctx(other), test_db.app_maker) as s:
            await s.execute(
                update(IntegrationAccount)
                .where(IntegrationAccount.id == account)
                .values(credential_id=stored.id)
            )
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert (await vault.reveal(s, _ctx(org), keyring, stored.id)).access_token is not None


@pytestmark_db
async def test_a_sign_in_is_deleted_when_its_last_account_is_revoked(
    client: AsyncClient, test_db: DbHandles, keyring: KmsKeyring
) -> None:
    org = await make_org(client)
    stored = await _store(test_db, org, keyring)
    accounts = [UUID((await connect(client, org, account_ref=r)).json()["id"]) for r in "ab"]
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        await s.execute(
            update(IntegrationAccount)
            .where(IntegrationAccount.id.in_(accounts))
            .values(credential_id=stored.id)
        )
        # An account still using it keeps the database from deleting it.
        with pytest.raises(IntegrityError):
            async with s.begin_nested():
                await vault.destroy(s, _ctx(org), stored.id, reason="test")

    def revoke(account: UUID) -> str:
        return f"{org.base}/brands/{org.brand_id}/integrations/{account}/revoke"

    assert (await client.post(revoke(accounts[0]), json={}, headers=auth(org.owner))).is_success
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert await vault.status(s, stored.id) is not None
    assert (await client.post(revoke(accounts[1]), json={}, headers=auth(org.owner))).is_success

    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert await s.scalar(select(IntegrationCredential)) is None
        rows = list(await s.scalars(select(IntegrationAccount).order_by(IntegrationAccount.id)))
        destroyed = await s.scalar(
            select(AuditEvent).where(AuditEvent.action == "vault.credential_destroyed")
        )
    assert [r.credential_id for r in rows] == [None, None]
    assert destroyed is not None
    assert destroyed.entity_id == stored.id
    assert destroyed.data == {"provider": "google", "version": 1, "reason": "integration revoked"}


@pytestmark_db
async def test_store_checks_what_it_is_given(
    client: AsyncClient, test_db: DbHandles, keyring: KmsKeyring
) -> None:
    org = await make_org(client)
    with pytest.raises(ValueError, match="access token is required"):
        await _store(test_db, org, keyring, access_token=SecretStr(""))
    with pytest.raises(ValueError, match="larger than the vault accepts"):
        await _store(test_db, org, keyring, access_token=SecretStr("x" * 20_000))
    soon = datetime.now(UTC) + timedelta(hours=1)
    assert (await _store(test_db, org, keyring, expires_at=soon)).expires_at == soon


def test_sealed_values_keep_their_provider() -> None:
    sealed = Sealed("local", "local:abc", b"w", b"n" * 12, b"c")
    assert repr(sealed) == "Sealed(provider='local', key_id='local:abc')"
