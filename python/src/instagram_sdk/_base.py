"""Shared request plumbing every API area builds on."""

import hashlib
import hmac
import json
import logging
import re
from collections.abc import AsyncIterator

import httpx

from .errors import _error, _parse, _unreached

GRAPH_URL = "https://graph.facebook.com"
DEFAULT_GRAPH_VERSION = "v27.0"

# Webhook attachment URLs live here (https://lookaside.fbsbx.com/ig_messaging_cdn/...); the
# access token is never sent to any other host.
MEDIA_HOSTS = (".fbsbx.com",)
_HOSTNAME = re.compile(r"[a-z0-9.-]+")  # httpx lets characters such as a backslash through

_SECRET_PARAMS = re.compile(r"\b(access_token|appsecret_proof|client_secret|code|input_token|signature)=[^&#]*")


def _hide_secrets(record: logging.LogRecord) -> bool:
    if isinstance(record.args, tuple):
        record.args = tuple(
            _SECRET_PARAMS.sub(r"\1=***", str(arg))
            if isinstance(arg, httpx.URL) and arg.host.endswith((".facebook.com", ".fbsbx.com")) else arg
            for arg in record.args)
    return True


# httpx logs full URLs at INFO, and Meta takes the app secret in the query string.
logging.getLogger("httpx").addFilter(_hide_secrets)


def _query(**values) -> dict:
    """Drop unset values; Graph expects arrays and objects in the query string as JSON."""
    return {
        k: json.dumps(v) if isinstance(v, (list, dict)) else v
        for k, v in values.items() if v is not None
    }


class _Base:
    def __init__(
        self,
        access_token: str,
        *,
        ig_id: str = "",
        graph_version: str = DEFAULT_GRAPH_VERSION,
        timeout: httpx.Timeout | float = 30.0,
        client: httpx.AsyncClient | None = None,
        app_secret: str | None = None,
    ) -> None:
        """`app_secret` signs every call with `appsecret_proof`, which Meta requires when the
        app has "Require app secret" switched on."""
        self.access_token = access_token
        self.ig_id = ig_id
        self.base_url = f"{GRAPH_URL}/{graph_version}"
        self.timeout = timeout
        self.client = client
        self.appsecret_proof = hmac.new(
            app_secret.encode(), access_token.encode(), hashlib.sha256).hexdigest() if app_secret else None

    async def request(
        self, method: str, path: str, *, timeout: httpx.Timeout | float | None = None,
        params: dict | None = None, **kwargs
    ) -> dict:
        """Call any Graph API path; extra kwargs go to httpx (json, data, files)."""
        method = method.upper()
        if self.appsecret_proof:
            params = {**(params or {}), "appsecret_proof": self.appsecret_proof}
        # Explicit per-call timeout: a shared client's own default must not apply here.
        timeout = timeout or self.timeout
        client = self.client or httpx.AsyncClient(timeout=timeout)
        try:
            response = await client.request(
                method, f"{self.base_url}/{path}", params=params, timeout=timeout,
                headers={"Authorization": f"Bearer {self.access_token}"},
                follow_redirects=False, **kwargs)
        except httpx.HTTPError as exc:
            raise _unreached(exc, method) from exc
        finally:
            if client is not self.client:
                await client.aclose()
        return _parse(response, method)

    async def paginate(self, path: str, **params) -> AsyncIterator[dict]:
        """Yield every item of a list endpoint, following `paging.cursors.after`."""
        params = _query(**params)
        while True:
            page = await self.request("GET", path, params=params)
            for item in page.get("data", []):
                yield item
            paging = page.get("paging") or {}
            after = (paging.get("cursors") or {}).get("after")
            if not after or not paging.get("next"):
                return
            params = {**params, "after": after}

    def _ig(self, ig_id: str | None) -> str:
        return ig_id or self.ig_id

    async def iter_media(self, url: str, *, max_bytes: int | None = None,
                         chunk_size: int = 65536) -> AsyncIterator[bytes]:
        """Stream a webhook attachment's URL in chunks. The token is only ever sent to Meta's own
        HTTPS media host, redirects are refused, and `max_bytes` stops oversized files.

        Unverified for Unified Login: Meta doesn't document how to download these URLs."""
        try:
            target = httpx.URL(url)
        except httpx.InvalidURL:
            raise _error("Untrusted media URL") from None
        if (target.scheme != "https" or target.userinfo or target.port is not None
                or not _HOSTNAME.fullmatch(target.host) or not target.host.endswith(MEDIA_HOSTS)):
            raise _error("Untrusted media URL")
        client = self.client or httpx.AsyncClient()
        try:
            async with client.stream(
                "GET", target, headers={"Authorization": f"Bearer {self.access_token}"},
                timeout=httpx.Timeout(120.0, connect=10.0), follow_redirects=False,
            ) as response:
                if response.is_redirect:
                    raise _error("Media redirects are not followed")
                if response.status_code >= 300:
                    await response.aread()
                    _parse(response)
                length = response.headers.get("content-length")
                if max_bytes is not None and length and length.isdigit() and int(length) > max_bytes:
                    raise _error("Media exceeds the size limit")
                size = 0
                async for chunk in response.aiter_bytes(chunk_size):
                    size += len(chunk)
                    if max_bytes is not None and size > max_bytes:
                        raise _error("Media exceeds the size limit")
                    yield chunk
        except httpx.HTTPError as exc:
            raise _unreached(exc, "GET") from exc
        finally:
            if client is not self.client:
                await client.aclose()

    async def download_media(self, url: str, *, max_bytes: int | None = None) -> bytes:
        """Whole file in memory; use iter_media to stream large files to disk."""
        return b"".join([chunk async for chunk in self.iter_media(url, max_bytes=max_bytes)])
