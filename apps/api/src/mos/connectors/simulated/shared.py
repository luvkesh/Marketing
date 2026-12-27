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

The stored state is JSON: dataclasses of the ``mos.connectors`` modules, enums, dates, times,
decimals, ids, bytes and the standard containers are tagged by type. Reading it back only
fills dataclass fields and builds those types; it never calls anything else, so a changed
or foreign value in Redis cannot run code.

One twin serves every organization and brand, and the Account ID a person types for a
practice account is free text, so two businesses can type the same one. Twins therefore
keep what they hold under ``tenant_ref(account)`` (organization, brand and Account ID), never
the Account ID alone: org B connecting ``demo-page`` reaches nothing org A's ``demo-page``
holds (security round, secrets #2). Practice state stored before this, under the bare
Account ID, belongs to no tenant and is reached by nobody. The helpers for tests
(``sent()``, ``posts()``, ...) take a bare Account ID too, and then read every tenant's
account of that ID (``names_ref``) or change the latest one (``chosen_ref``).
"""

import asyncio
import base64
import contextvars
import dataclasses
import enum
import functools
import importlib
import inspect
import json
import logging
import secrets
import time
import weakref
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Coroutine, Iterable
from datetime import date, datetime, timedelta
from datetime import time as dtime
from decimal import Decimal
from typing import Any, TypeVar
from uuid import UUID

from redis import Redis as SyncRedis
from redis.asyncio import Redis
from redis.exceptions import RedisError

from mos.connectors.sdk import Account, TransientError
from mos.core.config import get_settings

log = logging.getLogger(__name__)

KEY_PREFIX = "mos:twin"
LOCK_MS = 15_000
WAIT_SECONDS = 20.0
TTL_SECONDS = 90 * 86_400

_RELEASE = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"
)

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


def tenant_ref(account: Account) -> str:
    """Where a twin keeps an account's state: its organization, brand and Account ID."""
    return f"{account.organization_id}/{account.brand_id}/{account.account_ref}"


def bare_ref(stored: str) -> str:
    """The Account ID part of a ``tenant_ref`` (a bare ID is returned as it is)."""
    org, _, rest = stored.partition("/")
    brand, _, ref = rest.partition("/")
    try:
        UUID(org)
        UUID(brand)
    except ValueError:
        return stored
    return ref


def names_ref(stored: str, asked: str) -> bool:
    """For the test helpers: ``asked`` (a ``tenant_ref`` or a bare Account ID) names this
    stored account. Never used where an ``Account`` is at hand."""
    return stored == asked or bare_ref(stored) == asked


def chosen_ref(stored: Iterable[str], asked: str) -> str | None:
    """For the test helpers that change one account: ``asked`` itself when stored, else the
    latest stored account of that bare Account ID, else None."""
    found = None
    for ref in stored:
        if ref == asked:
            return ref
        if bare_ref(ref) == asked:
            found = ref
    return found


class StateError(ValueError):
    """Stored twin state that this code does not build."""


def _type_of(path: str) -> type:
    module, _, qualname = path.partition(":")
    if not module.startswith("mos.connectors.") or not qualname:
        raise StateError(f"{path} is not twin state")
    found: Any = importlib.import_module(module)
    for part in qualname.split("."):
        found = getattr(found, part, None)
    if not isinstance(found, type):
        raise StateError(f"{path} is not twin state")
    return found


def _path(cls: type) -> str:
    return f"{cls.__module__}:{cls.__qualname__}"


def _enc(value: Any) -> Any:
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, enum.Enum):
        return {"$enum": _path(type(value)), "v": _enc(value.value)}
    if isinstance(value, int | float):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = {f.name: _enc(getattr(value, f.name)) for f in dataclasses.fields(value)}
        return {"$dc": _path(type(value)), "f": fields}
    if isinstance(value, datetime):
        return {"$dt": value.isoformat()}
    if isinstance(value, date):
        return {"$d": value.isoformat()}
    if isinstance(value, dtime):
        return {"$t": value.isoformat()}
    if isinstance(value, timedelta):
        return {"$td": value.total_seconds()}
    if isinstance(value, Decimal):
        return {"$dec": str(value)}
    if isinstance(value, UUID):
        return {"$uuid": str(value)}
    if isinstance(value, bytes | bytearray):
        return {"$b": base64.b64encode(value).decode()}
    if isinstance(value, Counter):
        return {"$counter": [[_enc(k), _enc(v)] for k, v in value.items()]}
    if isinstance(value, defaultdict):
        factory = value.default_factory
        name = factory.__name__ if factory in (list, dict, set, int) else None
        if factory is not None and name is None:
            raise StateError(f"a defaultdict of {factory!r} is not twin state")
        return {"$dd": name, "i": [[_enc(k), _enc(v)] for k, v in value.items()]}
    if isinstance(value, dict):
        return {"$map": [[_enc(k), _enc(v)] for k, v in value.items()]}
    if isinstance(value, deque):
        return {"$deque": [_enc(v) for v in value], "n": value.maxlen}
    if isinstance(value, list):
        return [_enc(v) for v in value]
    if isinstance(value, tuple):
        return {"$tuple": [_enc(v) for v in value]}
    if isinstance(value, frozenset):
        return {"$fset": [_enc(v) for v in value]}
    if isinstance(value, set):
        return {"$set": [_enc(v) for v in value]}
    raise StateError(f"{type(value).__name__} is not twin state")


_FACTORIES: dict[str | None, Any] = {"list": list, "dict": dict, "set": set, "int": int, None: None}


def _dec(value: Any) -> Any:
    if isinstance(value, list):
        return [_dec(v) for v in value]
    if not isinstance(value, dict):
        return value
    if "$dc" in value:
        cls = _type_of(value["$dc"])
        if not dataclasses.is_dataclass(cls):
            raise StateError(f"{value['$dc']} is not twin state")
        made = object.__new__(cls)
        names = {f.name for f in dataclasses.fields(cls)}
        for name, raw in value["f"].items():
            if name in names:
                object.__setattr__(made, name, _dec(raw))
        return made
    if "$enum" in value:
        cls = _type_of(value["$enum"])
        if not issubclass(cls, enum.Enum):
            raise StateError(f"{value['$enum']} is not twin state")
        return cls(_dec(value["v"]))
    if "$dt" in value:
        return datetime.fromisoformat(value["$dt"])
    if "$d" in value:
        return date.fromisoformat(value["$d"])
    if "$t" in value:
        return dtime.fromisoformat(value["$t"])
    if "$td" in value:
        return timedelta(seconds=value["$td"])
    if "$dec" in value:
        return Decimal(value["$dec"])
    if "$uuid" in value:
        return UUID(value["$uuid"])
    if "$b" in value:
        return base64.b64decode(value["$b"])
    if "$counter" in value:
        return Counter({_dec(k): _dec(v) for k, v in value["$counter"]})
    if "$dd" in value:
        if value["$dd"] not in _FACTORIES:
            raise StateError("a defaultdict of that kind is not twin state")
        made_dd: defaultdict[Any, Any] = defaultdict(_FACTORIES[value["$dd"]])
        made_dd.update({_dec(k): _dec(v) for k, v in value["i"]})
        return made_dd
    if "$map" in value:
        return {_dec(k): _dec(v) for k, v in value["$map"]}
    if "$deque" in value:
        return deque((_dec(v) for v in value["$deque"]), maxlen=value["n"])
    if "$tuple" in value:
        return tuple(_dec(v) for v in value["$tuple"])
    if "$fset" in value:
        return frozenset(_dec(v) for v in value["$fset"])
    if "$set" in value:
        return {_dec(v) for v in value["$set"]}
    raise StateError("stored twin state has an unknown part")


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
    state = {a: _enc(getattr(twin, a)) for a in attrs}
    return json.dumps(state, separators=(",", ":"), sort_keys=False).encode()


def load(twin: object, attrs: tuple[str, ...], stored: bytes) -> None:
    raw = json.loads(stored)
    if not isinstance(raw, dict):
        raise StateError("stored twin state is not an object")
    state = {a: _dec(v) for a, v in raw.items()}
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
        cls.__twin_attrs__ = attrs  # type: ignore[attr-defined]
        return cls

    return decorate


def start_over(twins: Iterable[object]) -> list[str]:
    """Stores what each of these twins holds now as its platform's state, in place of what is
    stored, and returns the platforms. With twins just made this empties the practice
    platforms: deleting the keys would not, because a process that has read them keeps its
    own copy and stores it again. For recordings and browser tests (tests/e2e_fresh_twins.py)."""
    client = SyncRedis.from_url(str(get_settings().redis_url))
    done: list[str] = []
    try:
        for twin in twins:
            attrs = getattr(type(twin), "__twin_attrs__", None)
            if attrs is None:
                continue
            platform: str = twin.profile.platform  # type: ignore[attr-defined]
            client.set(f"{KEY_PREFIX}:{platform}", dump(twin, attrs), ex=TTL_SECONDS)
            done.append(platform)
    finally:
        client.close()
    return done
