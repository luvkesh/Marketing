"""Twin state shared by every process that runs a twin.

A twin keeps its platform (posts, pages, templates, messages, campaigns) in its own
attributes. The API and each Temporal worker build their own twins, so without sharing a
post the connectors worker published is unknown to the API's twin: a manual sync read no
numbers, a template sync marked a submitted template deleted, and a practice website went
stale after a publish. With ``simulated_shared_state`` on (the default), each public
coroutine of a decorated twin runs under a Redis lock for its platform, loads the twin's
state from Redis first and stores it again when it changed, so every process reads the
same platform. Twins serve only the demo realm, and Redis is reached by every process
already (``settings.redis_url``).

Tests that run every twin in one process turn the setting off (tests/conftest.py), so the
in-memory helpers (``sent()``, ``posts()``, ``reset()``) work as before. Without Redis the
twin falls back to its own memory, as it did before, and says so in the log once.

The stored state is a pickle read back with an unpickler that only builds the twins' own
classes, the standard containers and dates, never anything else.
"""

import asyncio
import contextvars
import functools
import inspect
import io
import logging
import pickle
import secrets
import time
import weakref
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from redis import Redis as SyncRedis
from redis.asyncio import Redis
from redis.exceptions import RedisError

from mos.connectors.sdk import TransientError
from mos.core.config import get_settings

log = logging.getLogger(__name__)

KEY_PREFIX = "mos:twin"
LOCK_MS = 15_000
WAIT_SECONDS = 20.0
TTL_SECONDS = 90 * 86_400

_RELEASE = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"
)
_BUILTINS = frozenset(
    {"set", "frozenset", "dict", "list", "tuple", "bytes", "bytearray", "str", "int"}
    | {"float", "bool", "complex"}
)
_MODULES = frozenset({"datetime", "zoneinfo", "decimal", "uuid", "collections"})

# The platforms whose lock this task holds, so a twin method calling another one of the
# same twin does not wait for its own lock.
_held: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar(
    "twin_state_held", default=frozenset()
)
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Redis]" = (
    weakref.WeakKeyDictionary()
)
_warned = False

C = TypeVar("C", bound=type)


class _Unpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        if (
            (module == "builtins" and name in _BUILTINS)
            or module in _MODULES
            or module.startswith("mos.connectors.")
        ):
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"{module}.{name} is not twin state")


def enabled() -> bool:
    return get_settings().simulated_shared_state


def _client() -> Redis:
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None:
        client = Redis.from_url(str(get_settings().redis_url))
        _clients[loop] = client
    return client


def dump(twin: object, attrs: tuple[str, ...]) -> bytes:
    return pickle.dumps({a: getattr(twin, a) for a in attrs}, protocol=5)


def load(twin: object, attrs: tuple[str, ...], stored: bytes) -> None:
    state = _Unpickler(io.BytesIO(stored)).load()
    for a in attrs:
        if a in state:
            setattr(twin, a, state[a])


async def _acquire(client: Redis, key: str) -> str:
    token = secrets.token_hex(8)
    deadline = time.monotonic() + WAIT_SECONDS
    while not await client.set(key, token, nx=True, px=LOCK_MS):
        if time.monotonic() > deadline:
            raise TransientError("the practice platform is busy; try again")
        await asyncio.sleep(0.02)
    return token


def _wrap(
    fn: Callable[..., Coroutine[Any, Any, Any]], attrs: tuple[str, ...]
) -> Callable[..., Coroutine[Any, Any, Any]]:
    @functools.wraps(fn)
    async def shared(self: Any, *args: Any, **kwargs: Any) -> Any:
        global _warned
        platform: str = self.profile.platform
        if not enabled() or platform in _held.get():
            return await fn(self, *args, **kwargs)
        key = f"{KEY_PREFIX}:{platform}"
        try:
            client = _client()
            token = await _acquire(client, f"{key}:lock")
        except RedisError:
            if not _warned:
                log.warning("twin state: Redis unreachable; each process keeps its own twins")
                _warned = True
            return await fn(self, *args, **kwargs)
        held = _held.set(_held.get() | {platform})
        try:
            before = await client.get(key)
            if isinstance(before, bytes):
                load(self, attrs, before)
            try:
                return await fn(self, *args, **kwargs)
            finally:
                # Stored even when the call raised: a twin counts a send it then fails.
                after = dump(self, attrs)
                if after != before:
                    await client.set(key, after, ex=TTL_SECONDS)
        finally:
            _held.reset(held)
            await client.eval(_RELEASE, 1, f"{key}:lock", token)

    shared.__twin_shared__ = True  # type: ignore[attr-defined]
    return shared


def _wrap_edit(fn: Callable[..., Any], attrs: tuple[str, ...]) -> Callable[..., Any]:
    """A plain (not async) helper that changes the twin, such as ``edit_on_site``, which
    the browser-test scripts call: it reads and stores the shared state the same way."""

    @functools.wraps(fn)
    def shared(self: Any, *args: Any, **kwargs: Any) -> Any:
        platform: str = self.profile.platform
        if not enabled() or platform in _held.get():
            return fn(self, *args, **kwargs)
        key = f"{KEY_PREFIX}:{platform}"
        client = SyncRedis.from_url(str(get_settings().redis_url))
        token = secrets.token_hex(8)
        try:
            deadline = time.monotonic() + WAIT_SECONDS
            while not client.set(f"{key}:lock", token, nx=True, px=LOCK_MS):
                if time.monotonic() > deadline:
                    raise TransientError("the practice platform is busy; try again")
                time.sleep(0.02)
        except RedisError:
            client.close()
            return fn(self, *args, **kwargs)
        try:
            before = client.get(key)
            if isinstance(before, bytes):
                load(self, attrs, before)
            try:
                return fn(self, *args, **kwargs)
            finally:
                after = dump(self, attrs)
                if after != before:
                    client.set(key, after, ex=TTL_SECONDS)
        finally:
            client.eval(_RELEASE, 1, f"{key}:lock", token)
            client.close()

    shared.__twin_shared__ = True  # type: ignore[attr-defined]
    return shared


def shared_state(*attrs: str, edits: tuple[str, ...] = ("reset",)) -> Callable[[C], C]:
    """Share ``attrs`` of a twin class between processes (see the module docstring): every
    public coroutine, and the plain helpers named in ``edits`` that change the twin."""

    def decorate(cls: C) -> C:
        for name, fn in inspect.getmembers(cls, inspect.iscoroutinefunction):
            if name.startswith("_") or getattr(fn, "__twin_shared__", False):
                continue
            setattr(cls, name, _wrap(fn, attrs))
        for name in edits:
            fn = getattr(cls, name, None)
            if fn is not None and not getattr(fn, "__twin_shared__", False):
                setattr(cls, name, _wrap_edit(fn, attrs))
        return cls

    return decorate
