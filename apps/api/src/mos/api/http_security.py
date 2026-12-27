"""HTTP hardening for the API (backlog 9.6.2): response security headers and request limits
per signed-in subject.

The API serves JSON (and server-sent events) to the web app and API clients, never pages,
so its content policy allows nothing to load and nothing to frame it. The interactive API
documentation pages (``/docs``, ``/redoc``) load their own scripts and keep no policy.
"""

import hashlib
import json
import logging
from collections.abc import Iterable

from redis.exceptions import RedisError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mos.connectors.ratelimit import BucketSpec, RateLimiter
from mos.core.errors import ProblemError

log = logging.getLogger("mos.security")

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HSTS = "max-age=31536000; includeSubDomains"
DOC_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc"})
# The bucket family in Redis; buckets are per subject, never per organization.
API_BUCKET = "api"


def security_headers(path: str, *, hosted: bool, authorized: bool) -> list[tuple[bytes, bytes]]:
    """The headers every response carries (unless the route already set the same one)."""
    headers = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (b"cross-origin-opener-policy", b"same-origin"),
        (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
    ]
    if path not in DOC_PATHS:
        headers.append((b"content-security-policy", API_CSP.encode()))
    if hosted:
        # Staging and production are only reached over TLS.
        headers.append((b"strict-transport-security", HSTS.encode()))
    if authorized:
        # A signed-in response is never kept by a shared or browser cache, unless the
        # route chose its own caching.
        headers.append((b"cache-control", b"no-store"))
    return headers


def _merge(
    existing: Iterable[tuple[bytes, bytes]], extra: list[tuple[bytes, bytes]]
) -> list[tuple[bytes, bytes]]:
    current = list(existing)
    present = {name.lower() for name, _ in current}
    return current + [(name, value) for name, value in extra if name not in present]


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, hosted: bool) -> None:
        self.app = app
        self.hosted = hosted

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        authorized = any(name == b"authorization" for name, _ in scope.get("headers") or [])
        extra = security_headers(
            str(scope.get("path", "")), hosted=self.hosted, authorized=authorized
        )

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = _merge(message.get("headers") or [], extra)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodyLimitMiddleware:
    """Refuse a request body larger than ``max_bytes`` with 413, without reading it all.

    Every route reads its body into memory before checking it, so without a limit one
    caller can make the process hold as much as they care to send. A declared
    ``Content-Length`` over the limit is refused before a byte is read; a body without one
    (chunked) is counted as it arrives and refused once it passes the limit.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.max_bytes <= 0:
            await self.app(scope, receive, send)
            return
        declared = next(
            (value for name, value in scope.get("headers") or [] if name == b"content-length"),
            None,
        )
        if declared is not None and declared.isdigit() and int(declared) > self.max_bytes:
            await self._refuse(send)
            return
        seen = 0
        started = False
        refused = False

        async def counted() -> Message:
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body") or b"")
                if seen > self.max_bytes:
                    refused = True
                    if not started:
                        await self._refuse(send)
                    # The route sees a caller that went away and stops reading.
                    return {"type": "http.disconnect"}
            return message

        async def forward(message: Message) -> None:
            nonlocal started
            if refused:
                return  # the 413 is the answer; whatever the route says after is dropped
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted, forward)
        except Exception:
            # After a refusal the route fails on the "caller went away" it was shown; that
            # is this middleware's doing and already answered, not an error to report.
            if not refused:
                raise

    async def _refuse(self, send: Send) -> None:
        body = json.dumps(
            {
                "type": "about:blank",
                "status": 413,
                "code": "body_too_large",
                "title": f"at most {self.max_bytes} bytes per request",
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/problem+json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def subject_key(issuer: str, subject: str) -> str:
    """The bucket of one signed-in subject: a digest, so no identifier lands in Redis."""
    return hashlib.sha256(f"{issuer}\x00{subject}".encode()).hexdigest()[:32]


async def enforce_request_limit(
    limiter: RateLimiter, key: str, *, per_minute: int, burst: int
) -> None:
    """Take one request from the subject's bucket, or refuse with 429 and Retry-After.

    The limit protects the service; it is not a governance control. If Redis cannot be
    reached the request goes on (logged), so a cache outage never takes the API down.
    """
    if per_minute == 0:
        return
    spec = BucketSpec(capacity=burst, refill_per_second=per_minute / 60)
    try:
        wait = await limiter.try_acquire(API_BUCKET, key, spec)
    except RedisError:
        log.warning("request limit not checked: redis unavailable")
        return
    if wait > 0:
        retry_after = max(1, int(wait + 0.999))
        raise ProblemError(
            429,
            "rate_limited",
            "too many requests",
            {"retry_after_seconds": retry_after, "limit_per_minute": per_minute},
            headers={"Retry-After": str(retry_after)},
        )


def public_key(kind: str, target: str) -> str:
    """The bucket of one public address (a link's counts, or all unknown short codes): a
    digest, so no identifier lands in Redis."""
    return "pub:" + hashlib.sha256(f"{kind}\x00{target}".encode()).hexdigest()[:32]


async def within_request_limit(
    limiter: RateLimiter, key: str, *, per_minute: int, burst: int
) -> bool:
    """Take one request from the bucket; False when it is empty. For public addresses that
    must keep working past the limit (a click still sends the visitor on, it is just not
    counted). Like ``enforce_request_limit``, a Redis outage lets the request through."""
    if per_minute == 0:
        return True
    spec = BucketSpec(capacity=burst, refill_per_second=per_minute / 60)
    try:
        wait = await limiter.try_acquire(API_BUCKET, key, spec)
    except RedisError:
        log.warning("request limit not checked: redis unavailable")
        return True
    return wait <= 0
