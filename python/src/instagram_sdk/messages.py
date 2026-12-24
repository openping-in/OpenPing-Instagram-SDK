"""Messages and sender actions."""

import httpx

from ._base import _Base


class MessagesAPI(_Base):
    # Meta documents POST /<IG_ID>/messages for Unified Login and says most bodies stay the same,
    # but shows the bodies themselves only for the other login types.

    async def send(self, to: str, message: dict, *, reply_to: str | None = None,
                   timeout: httpx.Timeout | float | None = None, ig_id: str | None = None) -> dict:
        """Send any message: `message` is Meta's object as-is, `to` the customer's
        Instagram-scoped ID. Returns {recipient_id, message_id}. Meta accepts it only while the
        messaging window is open, usually 24 hours from the customer's last message.

        `reply_to` (a message ID) is unverified for Unified Login."""
        payload: dict = {"recipient": {"id": to}, "message": message}
        if reply_to:
            payload["reply_to"] = {"mid": reply_to}
        return await self.request("POST", f"{self._ig(ig_id)}/messages", json=payload, timeout=timeout)

    async def send_text(self, to: str, text: str, *, reply_to: str | None = None,
                        ig_id: str | None = None) -> dict:
        """Text or a link, at most 1,000 bytes of UTF-8 (not characters)."""
        return await self.send(to, {"text": text}, reply_to=reply_to, ig_id=ig_id)
