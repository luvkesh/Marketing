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
