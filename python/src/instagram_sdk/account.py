"""Connected accounts, webhook subscriptions, and customer profiles."""

from ._base import _Base, _query


class AccountAPI(_Base):
    async def list_accounts(self, *, fields: str = "id,username", limit: int | None = None,
                            after: str | None = None) -> dict:
        """The Instagram professional accounts the client shared; one token covers them all."""
        return await self.request("GET", "me/assigned_instagram_accounts",
                                  params=_query(fields=fields, limit=limit, after=after))

    async def subscribe(self, fields: list[str], *, ig_id: str | None = None) -> dict:
        """Send this account's webhooks to your app. `fields`: messages, message_reactions,
        messaging_postbacks, messaging_referral, messaging_seen, ... . Also select them in the
        App Dashboard."""
        return await self.request("POST", f"{self._ig(ig_id)}/subscribed_apps",
                                  params={"subscribed_fields": ",".join(fields)})

    async def unsubscribe(self, *, ig_id: str | None = None) -> dict:
        return await self.request("DELETE", f"{self._ig(ig_id)}/subscribed_apps")
