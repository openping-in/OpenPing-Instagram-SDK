"""Messages and sender actions."""

import httpx

from ._base import _Base

# Meta fetches the file while the call waits, and gives up on a video only after 75 seconds.
MEDIA_TIMEOUT = 90.0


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

    async def send_media(self, to: str, kind: str, url: str, *, reply_to: str | None = None,
                         ig_id: str | None = None) -> dict:
        """`kind`: image (png, jpeg; 8 MB), video (mp4, ogg, avi, mov, webm), audio (aac, m4a,
        wav, mp4), or file (pdf), each of the last three up to 25 MB. Meta downloads `url`, so it
        must be public.

        Unverified for Unified Login: Meta shows this body only for the other login types."""
        message = {"attachment": {"type": kind, "payload": {"url": url}}}
        return await self.send(to, message, reply_to=reply_to, timeout=MEDIA_TIMEOUT, ig_id=ig_id)

    async def _sender_action(self, to: str, action: str, ig_id: str | None) -> dict:
        # Meta rejects a sender action that shares a request with a message.
        return await self.request("POST", f"{self._ig(ig_id)}/messages",
                                  json={"recipient": {"id": to}, "sender_action": action})

    async def mark_seen(self, to: str, *, ig_id: str | None = None) -> dict:
        """Show the customer's latest message as seen.

        Unverified for Unified Login: Meta shows this call only for the other login types."""
        return await self._sender_action(to, "mark_seen", ig_id)

    async def set_typing(self, to: str, on: bool = True, *, ig_id: str | None = None) -> dict:
        """Show or hide the typing indicator.

        Unverified for Unified Login: Meta shows this call only for the other login types."""
        return await self._sender_action(to, "typing_on" if on else "typing_off", ig_id)
