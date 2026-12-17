# Examples for .semgrep/mos.yml (not application code).
import os
import subprocess

import jwt
from sqlalchemy import text


def sql(session, name, table):
    # ruleid: mos-sql-string-building
    text(f"SELECT * FROM brand WHERE name = '{name}'")
    # ruleid: mos-sql-string-building
    session.execute("DELETE FROM %s" % table)
    # ruleid: mos-sql-string-building
    text("SELECT {}".format(name))
    # ok: mos-sql-string-building
    session.execute(text("SELECT * FROM brand WHERE name = :name"), {"name": name})


def shell(cmd):
    # ruleid: mos-no-shell
    subprocess.run(cmd, shell=True)
    # ruleid: mos-no-shell
    os.system(cmd)
    # ok: mos-no-shell
    subprocess.run(["python", "-I", "-m", "mos.knowledge.extract"], check=True)


def money(raw):
    # ruleid: mos-money-not-float
    price_minor = float(raw)
    # ruleid: mos-money-not-float
    budget: float = 10.5
    # ok: mos-money-not-float
    ratio = float(raw)
    return price_minor, budget, ratio


def tokens(token, key):
    # ruleid: mos-jwt-verify-signature
    jwt.decode(token, key, algorithms=["HS256"], options={"verify_signature": False})
    # ok: mos-jwt-verify-signature
    jwt.decode(token, key, algorithms=["HS256"], audience="mos-api")


def actions(sdk, request):
    # ruleid: mos-approved-action-only-from-gateway
    forged = ApprovedAction(request.id, "content.publish", {}, "0" * 64, "k")
    # ruleid: mos-approved-action-only-from-gateway
    also_forged = sdk.ApprovedAction(request.id, "ads.budget_change", {}, "0" * 64, "k")
    # ok: mos-approved-action-only-from-gateway
    redeemed = execution.redeem(session, ctx, key, token)
    return forged, also_forged, redeemed


def credentials(settings, session, ctx, account_id):
    from mos.vault import keys, service as vault
    from mos.vault.keys import build_opener

    # ruleid: mos-vault-open-only-in-worker
    opener = build_opener(settings)
    # ruleid: mos-vault-open-only-in-worker
    also = keys.build_opener(settings)
    # ruleid: mos-vault-open-only-in-worker
    tokens = vault.reveal(session, ctx, opener, account_id)
    # ok: mos-vault-open-only-in-worker
    sealer = keys.build_sealer(settings)
    # ok: mos-vault-open-only-in-worker
    status = vault.status(session, account_id)
    return also, tokens, sealer, status


def ingestion_keys(settings, session, ctx, key_id, now):
    from mos.vault import keys, secrets

    # ruleid: mos-vault-secret-open-only-for-ingestion
    keyring = keys.build_secret_keyring(settings)
    # ruleid: mos-vault-secret-open-only-for-ingestion
    opened = secrets.open_usable(session, keyring, key_id, "ingestion_key", now=now)
    # ruleid: mos-vault-secret-open-only-for-ingestion
    made = secrets.ensure(session, ctx, keyring, "customer_ref_key")
    # ok: mos-vault-secret-open-only-for-ingestion
    found = secrets.status(session, key_id)
    return opened, made, found
