"""Calls to a host a person named (a self-hosted Mastodon server), and nothing else.

A person types the server's name, so it could name an address inside our network (cloud
metadata, a database). Every call here:

- goes over HTTPS on port 443 to a DNS name, never an IP literal, with no redirects;
- resolves the name and refuses it unless every address is public
  (``mos.core.netguard.is_public``);
- connects to the address that was checked, with the name kept for the ``Host`` header and
  for TLS (SNI and the certificate check), so DNS cannot answer differently between the
  check and the connection (the same rule as ``mos.research.fetch``).
"""

import asyncio
import re
import socket
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import httpx

from mos.connectors.sdk import PermanentError, TransientError
from mos.core.netguard import is_public

Resolver = Callable[[str, int], Awaitable[list[str]]]
# A DNS name with at least one dot and a letters-only last label: no IP literals, ports,
# user names or paths.
HOST = r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)


def host_name(value: str) -> str:
    """The host a person typed, lower-cased, with an ``https://`` prefix and a trailing
    slash allowed; anything else is refused."""
    host = value.strip().lower()
    host = host.removeprefix("https://").rstrip("/")
    if re.fullmatch(HOST, host) is None:
        raise PermanentError("give the server's name, such as mastodon.social")
    return host


async def system_resolve(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as err:
        if err.errno == socket.EAI_NONAME:
            raise PermanentError(f"{host} does not exist") from None
        raise TransientError(f"{host} could not be looked up") from None
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=TIMEOUT,
        limits=httpx.Limits(max_keepalive_connections=0),
    )


class PublicHost:
    """Makes one HTTPS request at a time to a public host. ``allow_private`` is for local
    and CI runs only."""

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        resolve: Resolver = system_resolve,
        *,
        allow_private: bool = False,
    ) -> None:
        self._http = http or default_client()
        self._resolve = resolve
        self._allow_private = allow_private

    async def _address(self, host: str) -> str:
        addresses = await self._resolve(host, 443)
        if not addresses:
            raise TransientError(f"{host} could not be looked up")
        if not self._allow_private and any(not is_public(a) for a in addresses):
            raise PermanentError(f"{host} is not a public server")
        return addresses[0]

    async def request(
        self,
        method: str,
        host: str,
        path: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> httpx.Response:
        """One request to ``https://<host><path>``. Raises ``TransientError`` when the
        server cannot be reached; the caller maps the status codes."""
        host = host_name(host)
        address = await self._address(host)
        url = httpx.URL(scheme="https", host=address, port=443, path=path)
        request = self._http.build_request(
            method,
            url,
            params=params,
            data=data,
            headers={**(headers or {}), "Host": host},
            extensions={"sni_hostname": host},
        )
        try:
            return await self._http.send(request)
        except httpx.TransportError as exc:
            raise TransientError(f"{host} could not be reached") from exc
