# openping-instagram

Async Python client for Instagram direct messages: the Instagram API with Instagram Login
(`graph.instagram.com`, default `v27.0`). One dependency (`httpx`).

```python
from instagram_sdk import Instagram, InstagramError, iter_media, verify_challenge, verify_signature

ig = Instagram("ACCESS_TOKEN", account_id="IG_ACCOUNT_ID")   # account_id: user_id of `await ig.me()`

await ig.subscribe()                                         # start webhooks for the account
await ig.send_text("PERSON_ID", "Hi", reply_to="MESSAGE_ID")
await ig.send_reaction("PERSON_ID", "MESSAGE_ID", "👍")      # None takes it back

try:
    await ig.send_text("PERSON_ID", "Hi")
except InstagramError as error:
    if error.token_expired:  # its owner has to make a new token
        ...
    elif error.retryable:    # safe to send again
        ...
    elif error.maybe_sent:   # went out, no answer: may have been delivered
        ...                  # don't resend blindly

# A file someone sent: only ever fetched from Meta's own hosts
async for chunk in iter_media(attachment["payload"]["url"], max_bytes=25_000_000):
    ...

# Webhooks
verify_challenge(request.query_params, VERIFY_TOKEN)          # setup handshake
verify_signature(APP_SECRET, raw_body, request.headers.get("X-Hub-Signature-256"))
```

You can only message someone within 24 hours of their last message to you.
Tokens last 60 days: call `refresh_token()` on one that is at least a day old to get another 60.
For bulk sends, pass one shared `httpx.AsyncClient` (`Instagram(..., client=client)`).

| Area | Methods |
| --- | --- |
| Messages | `send_text`, `send_reaction`, `send_message` (raw payload) |
| Account | `me`, `get_profile`, `refresh_token`, `subscribe`, `unsubscribe` |
| Files | `iter_media` |
| Webhooks | `verify_challenge`, `verify_signature` |
| Anything else | `request("GET", "<path>", params=..., json=...)` |

Test (from `python/`): `uv run --isolated --no-project --with . python tests/test_instagram_sdk.py`

## License

Apache-2.0
