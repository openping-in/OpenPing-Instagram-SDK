"""Connected accounts, webhook subscriptions, and customer profiles."""

from ._base import _Base, _query


class AccountAPI(_Base):
    async def list_accounts(self, *, fields: str = "id,username", limit: int | None = None,
                            after: str | None = None) -> dict:
        """The Instagram professional accounts the client shared; one token covers them all."""
        return await self.request("GET", "me/assigned_instagram_accounts",
                                  params=_query(fields=fields, limit=limit, after=after))
