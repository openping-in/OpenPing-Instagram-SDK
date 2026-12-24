"""The client: one Instagram professional account's token."""

import httpx

from .errors import InstagramError, _parse, _unreached

HOST = "https://graph.instagram.com"
# Meta's own pages disagree on what these are called, so subscribe() uses the fullest set it accepts.
WEBHOOK_FIELDS = (
    "messages,messaging_postbacks,messaging_seen,message_reactions,message_echoes",
    "messages,messaging_postbacks,messaging_seen,message_reactions",
    "messages,messaging_postbacks,messaging_seen,messaging_reactions",
    "messages",
)


class Instagram:
    """`account_id` is the professional account's ID, the `user_id` of `me()`. Pass a shared `client` to
    pool connections across many sends; without one, each call opens and closes its own."""

    def __init__(self, access_token: str, *, account_id: str = "", graph_version: str = "v27.0",
                 timeout: httpx.Timeout | float = 30.0, client: httpx.AsyncClient | None = None) -> None:
        self.access_token = access_token
        self.account_id = account_id
        self.graph_version = graph_version
        self.timeout = timeout
        self.client = client

    async def request(self, method: str, path: str, *, timeout: httpx.Timeout | float | None = None, **kwargs) -> dict:
        """Call any API path; extra kwargs go to httpx (params, json). A path starting with "/" gets no version."""
        url = f"{HOST}{path}" if path.startswith("/") else f"{HOST}/{self.graph_version}/{path}"
        timeout = timeout or self.timeout  # explicit: a shared client's own default must not apply here
        client = self.client or httpx.AsyncClient()
        try:
            # The token goes in the header, never the URL: httpx logs URLs.
            response = await client.request(method, url, headers={"Authorization": f"Bearer {self.access_token}"},
                                            timeout=timeout, **kwargs)
        except httpx.HTTPError as exc:
            raise _unreached(exc, method) from exc
        finally:
            if client is not self.client:
                await client.aclose()
        return _parse(response, method)

    # -- Account

    async def me(self, fields: str = "user_id,username") -> dict:
        """The token's account. `user_id` is what webhooks name it by."""
        return await self.request("GET", "me", params={"fields": fields})

    async def get_profile(self, person_id: str, fields: str = "name,username", *,
                          timeout: httpx.Timeout | float | None = None) -> dict:
        """Someone who has written to the account."""
        return await self.request("GET", person_id, params={"fields": fields}, timeout=timeout)

    async def refresh_token(self) -> dict:
        """{access_token, expires_in}: a new 60-day token. This one must be at least a day old, and not expired."""
        return await self.request("GET", "/refresh_access_token", params={"grant_type": "ig_refresh_token"})

    async def subscribe(self, fields: str | None = None) -> dict:
        """Start webhooks for the account. Without `fields`, the fullest set for messaging that Meta accepts."""
        path = f"{self.account_id}/subscribed_apps"
        if fields is not None:
            return await self.request("POST", path, params={"subscribed_fields": fields})
        for fields in WEBHOOK_FIELDS:
            try:
                return await self.request("POST", path, params={"subscribed_fields": fields})
            except InstagramError as error:
                if error.status_code != 400 or error.token_expired or fields == WEBHOOK_FIELDS[-1]:
                    raise
        raise AssertionError("unreachable")

    async def unsubscribe(self) -> dict:
        return await self.request("DELETE", f"{self.account_id}/subscribed_apps")

    # -- Messages. Only within 24 hours of the person's last message.

    async def send_message(self, payload: dict) -> dict:
        """The raw body of POST /messages. A message answers {recipient_id, message_id}."""
        return await self.request("POST", f"{self.account_id}/messages", json=payload)

    async def send_text(self, to: str, text: str, *, reply_to: str | None = None) -> dict:
        """Up to 1,000 bytes of UTF-8. `reply_to` is the ID of a message to quote."""
        return await self.send_message({"recipient": {"id": to}, "message": {"text": text},
                                        **({"reply_to": {"mid": reply_to}} if reply_to else {})})

    async def send_reaction(self, to: str, message_id: str, emoji: str | None) -> dict:
        """React to a message; None takes the reaction back."""
        return await self.send_message({
            "recipient": {"id": to}, "sender_action": "react" if emoji else "unreact",
            "payload": {"message_id": message_id, **({"reaction": emoji} if emoji else {})}})
