"""The client, and the Unified Login token exchange."""

import httpx

from ._base import DEFAULT_GRAPH_VERSION, GRAPH_URL, _query
from .account import AccountAPI
from .errors import _error, _parse, _unreached
from .messages import MessagesAPI


class Instagram(MessagesAPI, AccountAPI):
    """One access token. Pass a shared `client` to pool connections across many sends; without
    one, each call opens and closes its own.

    `ig_id` is the default Instagram professional account; every method that acts on one also
    accepts it as an argument, since one token can cover several accounts."""


async def exchange_code(code: str, *, app_id: str, app_secret: str, redirect_uri: str | None = None,
                        graph_version: str = DEFAULT_GRAPH_VERSION) -> str:
    """Unified Login: trade the code Meta sent to your redirect URL for the client's Business
    Integration System User token. Use the Meta app's ID and secret, not the Instagram app's.

    Meta's Unified Login guide omits `redirect_uri`, but its manual login flow guide requires it;
    pass the same URL the login used if Meta rejects the code without it."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(
                f"{GRAPH_URL}/{graph_version}/oauth/access_token",
                params=_query(client_id=app_id, client_secret=app_secret, code=code,
                              redirect_uri=redirect_uri),
            )
        except httpx.HTTPError as exc:
            raise _unreached(exc, "GET") from exc
    token = _parse(response).get("access_token")
    if not token:
        raise _error("Meta returned no access token")
    return token
