"""Files people send: a webhook brings a link to each."""

from collections.abc import AsyncIterator
from urllib.parse import urljoin, urlsplit

import httpx

from .errors import _error, _parse, _unreached

# Where Meta serves received files from. Nothing else is ever fetched.
MEDIA_HOSTS = ("cdninstagram.com", "fbcdn.net", "fbsbx.com")
MAX_REDIRECTS = 3


def _trusted(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and port in (None, 443) and not parts.username and not parts.password
            and any(host == h or host.endswith("." + h) for h in MEDIA_HOSTS))


async def iter_media(url: str, *, max_bytes: int | None = None, chunk_size: int = 65536,
                     client: httpx.AsyncClient | None = None) -> AsyncIterator[bytes]:
    """Stream a file from the link in a webhook. Only from Meta's own HTTPS hosts, wherever it redirects,
    and `max_bytes` stops oversized files. No token is needed or sent: the link is signed, and expires."""
    own = client or httpx.AsyncClient()
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if not _trusted(url):
                raise _error("Untrusted media URL")
            async with own.stream("GET", url, timeout=httpx.Timeout(120.0, connect=10.0), follow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code >= 400:
                    await response.aread()
                    _parse(response)
                size = 0
                async for chunk in response.aiter_bytes(chunk_size):
                    size += len(chunk)
                    if max_bytes is not None and size > max_bytes:
                        raise _error("Media exceeds the size limit")
                    yield chunk
                return
        raise _error("The media link redirects too often")
    except httpx.HTTPError as exc:
        raise _unreached(exc, "GET") from exc
    finally:
        if own is not client:
            await own.aclose()
