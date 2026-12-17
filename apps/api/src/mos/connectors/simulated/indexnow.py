"""A twin of an IndexNow endpoint (backlog 6.9.4), for the CMS twins.

The CMS twins send through the real ``IndexNowClient`` with this endpoint as its transport,
so the request it builds and the answers it reads are the ones a real endpoint sees; no
network call is made. It answers as the documentation says an endpoint does
(https://www.indexnow.org/documentation, read 2026-12-17): 400 for a body that is not
IndexNow's, 422 for an address off the host, 403 when the host does not serve the key in
``/<key>.txt``, otherwise 200. It reads the key file from the CMS twin that sent the request
(``KeyFiles``), as a search engine would fetch it, and keeps what it received for tests.
"""

import json
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from mos.connectors import indexnow

# The key file's body as the host serves it at a path, or None when it serves nothing.
KeyFiles = Callable[[str, str], Awaitable[str | None]]


class SimulatedIndexNow:
    def __init__(self, key_files: KeyFiles) -> None:
        self._key_files = key_files
        self.received: list[dict[str, object]] = []

    def client(self) -> indexnow.IndexNowClient:
        transport = httpx.MockTransport(self.handle)
        return indexnow.IndexNowClient(httpx.AsyncClient(transport=transport))

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or request.url.path != "/indexnow":
            return httpx.Response(404)
        try:
            body = json.loads(request.content)
            host, key, urls = str(body["host"]), str(body["key"]), list(body["urlList"])
        except (ValueError, KeyError, TypeError):
            return httpx.Response(400)
        if not indexnow.KEY.fullmatch(key) or not urls:
            return httpx.Response(400)
        if any(urlsplit(str(u)).hostname != host for u in urls):
            return httpx.Response(422)
        served = await self._key_files(host, indexnow.key_file_path(key))
        if served is None or served.strip() != key:
            return httpx.Response(403)
        self.received.append({"host": host, "urls": urls})
        return httpx.Response(200)
