"""Connected accounts, webhook subscriptions, and customer profiles."""

from ._base import _Base, _query

PROFILE_FIELDS = ("name,username,profile_pic,is_verified_user,follower_count,"
                  "is_user_follow_business,is_business_follow_user")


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

    async def get_user_profile(self, igsid: str, *, fields: str = PROFILE_FIELDS) -> dict:
        """A customer, by the Instagram-scoped ID from a webhook. Meta allows it only after they
        message the account or tap an ice breaker or menu. `profile_pic` expires in a few days.

        Unverified for Unified Login: Meta shows this call only for the other login types."""
        return await self.request("GET", igsid, params={"fields": fields})
