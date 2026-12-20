"""A stand-in for the parts of the WorkOS API the app's own sign-in screens use, for local
and CI runs only (e2e/own-sign-in.spec.ts): ``uvicorn mos.iam.workos_twin:app --port 8020``.

It behaves like WorkOS with multi-factor auth Required, as read in the docs on 2026-12-20
(workos.com/docs/reference/authkit/authentication, /authentication-errors, /mfa,
/magic-auth, /password-reset, /user/create): every sign-in ends in ``mfa_enrollment`` or
``mfa_challenge`` before tokens are given, new users must verify their email first, and
session tokens are RS256 JWTs from ``/user_management/<client id>`` with a ``sid``. Every
emailed or authenticator code is 123456. Nothing here is used outside local and CI.
"""

import base64
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from jwt.algorithms import RSAAlgorithm

CODE = "123456"
# A real, scannable QR code for DEMO_SETUP_KEY (drawn once with segno, so the twin needs no
# QR library): otpauth://totp/AutoGrow%20X:demo?secret=JBSWY3DPEHPK3PXP&issuer=AutoGrow%20X
DEMO_SETUP_KEY = "JBSWY3DPEHPK3PXP"
TOTP_IMAGE = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAPYAAAD2AQAAAADNaUdlAAAB2klEQVR42u1ZwY3DMAwTzgN4JK/ukTyAAZ1Eym5e"
    "/RUFgRp5NMmHckiKcs3frm2/9x9+vyxWy5+xRlvDuu/uhtv9Z+/Xt98H/hF1tGV5eSLffe4oJJ4uDfwGtLHzccUt"
    "kaMiIfzT+iR/dpUjhT9UELQJ2oM8LoU/0XoiJ/iUrRL/4T8g//OS8Z9aMyXwKKf8VYE/ueE+HYQP849aUgJBnu4a"
    "/EnM0bCSMxtPQrz5RUT0y26Lbnz9n0RS0S8taJaLGok0RfgT4Nm8jpwXRAEVaPAnaN+djYxGxHYs4j8BHpvf04IC"
    "P5VLRYvoN6ne0IVpPpaKHhr9N50f/n/CM58wRUj035QqNhzgnYMAOpoGfrv8B/Ov/4vsP/osmBMl4FvU55DJnz05"
    "E7Abth1amClhkfzzCmxmHIQd/VfF/xsiBFMcmlfNvzLnD8uOYb4SkQ7/MS0uhufB/AZRm4p/XvPZdZA1OMKr5DeO"
    "uhxeGN4uhVTyg8P200VRRZmPSP4/tMkWUG2X7yTwc6EK/qAd8VxI5vynYn/RaZuU/9+0aaMkvEbdypx/Do4wNYKt"
    "Iw2d83NaUM2/ZygWOn9G8qSWgVzF/5/87yVhTmQy54fGCGrsvIzTOv339//mF9//A+r7TrSrPjvzAAAAAElFTkSu"
    "QmCC"
)


@dataclass
class TwinUser:
    id: str
    email: str
    password: str | None
    email_verified: bool
    factors: list[str] = field(default_factory=list)


@dataclass
class Twin:
    base: str
    users: dict[str, TwinUser] = field(default_factory=dict)
    pending: dict[str, tuple[str, str]] = field(default_factory=dict)  # token -> (user id, stage)
    challenges: dict[str, str] = field(default_factory=dict)  # challenge id -> user id
    codes: dict[str, str] = field(default_factory=dict)  # authorization code -> user id
    resets: dict[str, str] = field(default_factory=dict)  # reset token -> user id
    key: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=3072)
    )

    def by_email(self, email: str) -> TwinUser | None:
        return next((u for u in self.users.values() if u.email == email.lower()), None)

    def add(self, email: str, password: str | None, verified: bool) -> TwinUser:
        user = TwinUser(f"user_{secrets.token_hex(13).upper()}", email.lower(), password, verified)
        self.users[user.id] = user
        return user


def _id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(13).upper()}"


def _user_json(user: TwinUser) -> dict[str, Any]:
    return {
        "object": "user",
        "id": user.id,
        "email": user.email,
        "email_verified": user.email_verified,
    }


def create_app(client_id: str | None = None, api_key: str | None = None) -> FastAPI:
    environment = os.environ.get("MOS_ENVIRONMENT", "local")
    if environment not in {"local", "ci"}:
        raise RuntimeError("the WorkOS twin is for local and CI runs only")
    client = client_id or os.environ.get("MOS_AUTH_SESSION_CLIENT_ID", "client_TWIN")
    key = api_key or os.environ.get("MOS_WORKOS_API_KEY", "sk_test_twin")
    base = os.environ.get("MOS_WORKOS_API_URL", "http://localhost:8020").rstrip("/")
    # "optional": WorkOS multi-factor auth set to Optional (the app asks for its own second
    # step, MOS_SECOND_STEP=own): people without a factor get tokens straight away.
    mfa_optional = os.environ.get("MOS_TWIN_MFA", "required") == "optional"
    twin = Twin(base=base)
    app = FastAPI(title="WorkOS twin")

    def refuse(code: str, message: str, status: int = 400, **extra: Any) -> JSONResponse:
        return JSONResponse({"code": code, "message": message, **extra}, status_code=status)

    def authorized(request: Request) -> bool:
        return request.headers.get("authorization") == f"Bearer {key}"

    def tokens(user: TwinUser, sid: str | None = None) -> dict[str, Any]:
        now = int(time.time())
        session = sid or _id("session")
        claims = {
            "iss": f"{base}/user_management/{client}",
            "sub": user.id,
            "sid": session,
            "client_id": client,
            "iat": now,
            "exp": now + 300,
        }
        access = jwt.encode(claims, twin.key, algorithm="RS256", headers={"kid": "twin"})
        refresh = base64.urlsafe_b64encode(f"{user.id}:{session}".encode()).decode()
        return {
            "user": _user_json(user),
            "access_token": access,
            "refresh_token": refresh,
            "authentication_method": "Password",
        }

    def second_factor(user: TwinUser) -> JSONResponse:
        token = _id("pat")
        if not user.factors and mfa_optional:
            return JSONResponse(tokens(user))
        if not user.factors:
            twin.pending[token] = (user.id, "enrol")
            return refuse(
                "mfa_enrollment",
                "The user must enroll in MFA to finish authenticating.",
                pending_authentication_token=token,
                user=_user_json(user),
            )
        twin.pending[token] = (user.id, "challenge")
        return refuse(
            "mfa_challenge",
            "The user must complete an MFA challenge to finish authenticating.",
            pending_authentication_token=token,
            authentication_factors=[{"id": f, "type": "totp"} for f in user.factors],
            user=_user_json(user),
        )

    def signed_in(user: TwinUser) -> JSONResponse:
        if not user.email_verified:
            token = _id("pat")
            twin.pending[token] = (user.id, "verify")
            return refuse(
                "email_verification_required",
                "Email ownership must be verified before authentication.",
                pending_authentication_token=token,
                email=user.email,
                email_verification_id=_id("email_verification"),
            )
        return second_factor(user)

    @app.get("/sso/jwks/{jwks_client}")
    async def jwks(jwks_client: str) -> dict[str, Any]:
        public = RSAAlgorithm.to_jwk(twin.key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": "twin", "use": "sig", "alg": "RS256"}]}

    @app.post("/user_management/users")
    async def create_user(request: Request) -> JSONResponse:
        if not authorized(request):
            return refuse("unauthorized", "bad key", 401)
        body = await request.json()
        if twin.by_email(str(body.get("email", ""))):
            return refuse("user_creation_error", "A user with this email already exists.", 422)
        user = twin.add(str(body["email"]), body.get("password"), bool(body.get("email_verified")))
        return JSONResponse(_user_json(user), status_code=201)

    @app.get("/user_management/users/{user_id}")
    async def get_user(user_id: str, request: Request) -> JSONResponse:
        user = twin.users.get(user_id)
        if not authorized(request) or user is None:
            return refuse("not_found", "no such user", 404)
        return JSONResponse(_user_json(user))

    @app.post("/user_management/magic_auth")
    async def magic_auth(request: Request) -> JSONResponse:
        if not authorized(request):
            return refuse("unauthorized", "bad key", 401)
        body = await request.json()
        user = twin.by_email(str(body["email"])) or twin.add(str(body["email"]), None, False)
        return JSONResponse(
            {
                "object": "magic_auth",
                "id": _id("magic_auth"),
                "user_id": user.id,
                "email": user.email,
            }
        )

    @app.post("/user_management/users/{user_id}/email_verification/send")
    async def send_verification(user_id: str, request: Request) -> JSONResponse:
        if not authorized(request) or user_id not in twin.users:
            return refuse("not_found", "no such user", 404)
        return JSONResponse({"user": _user_json(twin.users[user_id])})

    @app.post("/user_management/password_reset")
    async def password_reset(request: Request) -> JSONResponse:
        if not authorized(request):
            return refuse("unauthorized", "bad key", 401)
        body = await request.json()
        user = twin.by_email(str(body["email"]))
        if user is None:
            return refuse("not_found", "no such user", 404)
        token = secrets.token_urlsafe(16)
        twin.resets[token] = user.id
        url = (
            f"{os.environ.get('MOS_WEB_URL', 'http://localhost:3000')}/sign-in/reset?token={token}"
        )
        return JSONResponse(
            {
                "object": "password_reset",
                "id": _id("password_reset"),
                "user_id": user.id,
                "email": user.email,
                "password_reset_token": token,
                "password_reset_url": url,
            }
        )

    @app.get("/twin/password-resets/{email}")
    async def last_reset(email: str) -> JSONResponse:
        user = twin.by_email(email)
        token = next(
            (t for t, uid in reversed(twin.resets.items()) if user and uid == user.id), None
        )
        return JSONResponse({"token": token})

    @app.post("/user_management/password_reset/confirm")
    async def confirm_reset(request: Request) -> JSONResponse:
        if not authorized(request):
            return refuse("unauthorized", "bad key", 401)
        body = await request.json()
        user_id = twin.resets.pop(str(body.get("token")), None)
        if user_id is None:
            return refuse("password_reset_token_invalid", "token not valid", 400)
        user = twin.users[user_id]
        user.password = str(body["new_password"])
        user.email_verified = True
        return JSONResponse({"user": _user_json(user)})

    @app.post("/user_management/users/{user_id}/auth_factors")
    async def enrol(user_id: str, request: Request) -> JSONResponse:
        if not authorized(request) or user_id not in twin.users:
            return refuse("not_found", "no such user", 404)
        factor = _id("auth_factor")
        challenge = _id("auth_challenge")
        twin.users[user_id].factors.append(factor)
        twin.challenges[challenge] = user_id
        secret = DEMO_SETUP_KEY
        return JSONResponse(
            {
                "authentication_factor": {
                    "object": "authentication_factor",
                    "id": factor,
                    "type": "totp",
                    "totp": {
                        "issuer": "AutoGrow X",
                        "user": twin.users[user_id].email,
                        "qr_code": TOTP_IMAGE,
                        "secret": secret,
                        "uri": f"otpauth://totp/AutoGrow%20X:{twin.users[user_id].email}?secret={secret}",
                    },
                },
                "authentication_challenge": {"object": "authentication_challenge", "id": challenge},
            }
        )

    @app.post("/auth/factors/{factor_id}/challenge")
    async def challenge(factor_id: str, request: Request) -> JSONResponse:
        owner = next((u for u in twin.users.values() if factor_id in u.factors), None)
        if not authorized(request) or owner is None:
            return refuse("not_found", "no such factor", 404)
        challenge_id = _id("auth_challenge")
        twin.challenges[challenge_id] = owner.id
        return JSONResponse({"object": "authentication_challenge", "id": challenge_id})

    @app.get("/user_management/authorize")
    async def authorize(request: Request) -> RedirectResponse:
        params = request.query_params
        who = (params.get("provider") or params.get("organization_id") or "sso").lower()
        email = f"{who}@social.example.test"
        user = twin.by_email(email) or twin.add(email, None, True)
        code = secrets.token_urlsafe(12)
        twin.codes[code] = user.id
        query = urlencode({"code": code, "state": params.get("state", "")})
        return RedirectResponse(f"{params['redirect_uri']}?{query}", status_code=302)

    @app.post("/user_management/authenticate")
    async def authenticate(request: Request) -> JSONResponse:
        body = await request.json()
        if body.get("client_id") != client or body.get("client_secret") != key:
            return refuse("invalid_client", "bad client", 401)
        grant = body.get("grant_type")
        if grant == "password":
            user = twin.by_email(str(body.get("email", "")))
            if user is None or user.password is None or user.password != body.get("password"):
                return refuse("invalid_credentials", "Invalid credentials.", 400)
            return signed_in(user)
        if grant == "urn:workos:oauth:grant-type:magic-auth:code":
            user = twin.by_email(str(body.get("email", "")))
            if user is None or body.get("code") != CODE:
                return refuse("invalid_one_time_code", "Invalid code.", 400)
            user.email_verified = True
            return second_factor(user)
        if grant == "urn:workos:oauth:grant-type:email-verification:code":
            found = twin.pending.get(str(body.get("pending_authentication_token")))
            if found is None or body.get("code") != CODE:
                return refuse("invalid_one_time_code", "Invalid code.", 400)
            twin.pending.pop(str(body.get("pending_authentication_token")))
            user = twin.users[found[0]]
            user.email_verified = True
            return second_factor(user)
        if grant == "urn:workos:oauth:grant-type:mfa-totp":
            found = twin.pending.get(str(body.get("pending_authentication_token")))
            owner = twin.challenges.get(str(body.get("authentication_challenge_id")))
            if found is None or owner != found[0] or body.get("code") != CODE:
                return refuse("mfa_verification_failed", "Invalid code.", 400)
            twin.pending.pop(str(body.get("pending_authentication_token")))
            return JSONResponse(tokens(twin.users[found[0]]))
        if grant == "authorization_code":
            user_id = twin.codes.pop(str(body.get("code")), None)
            if user_id is None:
                return refuse("invalid_grant", "bad code", 400)
            return second_factor(twin.users[user_id])
        if grant == "refresh_token":
            try:
                user_id, sid = (
                    base64.urlsafe_b64decode(str(body.get("refresh_token"))).decode().split(":")
                )
            except ValueError:
                return refuse("invalid_grant", "bad refresh token", 400)
            if user_id not in twin.users:
                return refuse("invalid_grant", "bad refresh token", 400)
            return JSONResponse(tokens(twin.users[user_id], sid))
        return refuse("unsupported_grant_type", "unsupported", 400)

    @app.get("/user_management/sessions/logout")
    async def logout(request: Request) -> RedirectResponse:
        return RedirectResponse(request.query_params.get("return_to", "http://localhost:3000/"))

    return app


def __getattr__(name: str) -> Any:
    # ``uvicorn mos.iam.workos_twin:app`` builds it on first use, from the environment.
    if name == "app":
        return create_app()
    raise AttributeError(name)
