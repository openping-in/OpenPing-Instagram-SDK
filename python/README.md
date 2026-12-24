# openping-instagram

Async Python client for Instagram messaging with Meta's
[Instagram API with Unified Login](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login)
(Graph API, default `v27.0`). One dependency (`httpx`). Not published yet.

```bash
pip install "git+https://github.com/openping-in/OpenPing-Instagram-SDK#subdirectory=python"
```

```python
from instagram_sdk import Instagram, InstagramError, exchange_code, verify_challenge, verify_signature

# After login: trade the code for a token, then find and subscribe the client's accounts
token = await exchange_code(code, app_id="META_APP_ID", app_secret="META_APP_SECRET")
ig = Instagram(token, app_secret="META_APP_SECRET")
for account in (await ig.list_accounts())["data"]:
    await ig.subscribe(["messages", "messaging_postbacks"], ig_id=account["id"])

# Reply to a customer (the IGSID comes from the webhook's sender.id)
ig = Instagram(token, ig_id="IG_ID")
await ig.mark_seen("IGSID")
await ig.set_typing("IGSID")
try:
    await ig.send_text("IGSID", "Hi")
except InstagramError as error:
    if error.retryable:      # never reached Meta, or throttled
        ...                  # safe to send again
    elif error.maybe_sent:   # went out, outcome unknown: may have been delivered
        ...                  # don't resend blindly
    print(error.status_code, error.detail)

async for account in ig.paginate("me/assigned_instagram_accounts", fields="id,username"):
    ...

# Webhooks (use the Meta app's secret)
verify_challenge(request.query_params, VERIFY_TOKEN)          # setup handshake
verify_signature(APP_SECRET, raw_body, request.headers.get("X-Hub-Signature-256"))
```

`ig_id` is a default; every method that acts on an account also takes it as an argument.
For many sends, pass one shared `httpx.AsyncClient` (`Instagram(..., client=client)`).
Pass `app_secret=` to sign every call with `appsecret_proof`.
Anything not wrapped: `await ig.request("GET", "<path>", params=..., json=...)`.

## Requirements

- A Business Integration System User access token from Unified Login, with `instagram_basic` and
  `instagram_manage_messages`. Tokens from the older Instagram Login (`graph.instagram.com`,
  `instagram_business_*`) don't work here.
- "Allow access to messages" switched on in the client's Instagram app.
- A customer who wrote first: the messaging window is usually 24 hours from their last message.

## Coverage

Checked against Meta's docs on 2026-12-24. Nothing has been run against a live account yet.

- **Documented**: Meta shows this call for Unified Login.
- **Unverified**: Meta shows this call or body only for its other login types, or not at all.

| Method | Call | Unified Login |
| --- | --- | --- |
| `exchange_code` | `GET /oauth/access_token` | Documented. The Unified Login guide omits `redirect_uri`, the manual login flow guide requires it; it is optional here |
| `list_accounts` | `GET /me/assigned_instagram_accounts` | Documented |
| `subscribe`, `unsubscribe` | `POST`, `DELETE /<IG_ID>/subscribed_apps` | Documented |
| `send`, `send_text` | `POST /<IG_ID>/messages` | Call documented; bodies shown only for the other login types ("most request bodies stay the same") |
| `send_media` | same | Unverified body |
| `reply_to=` | same | Unverified |
| `mark_seen`, `set_typing` | same, `sender_action` | Unverified |
| `get_user_profile` | `GET /<IGSID>` | Unverified |
| `iter_media`, `download_media` | webhook attachment URL | Unverified: Meta doesn't document the download, or whether it needs the token |
| `app_secret=` | `appsecret_proof` | Documented for all Graph API calls |
| `request`, `paginate` | any path | |
| `verify_challenge`, `verify_signature` | webhook checks | Documented |

Limits: text up to 1,000 bytes of UTF-8; images 8 MB; video, audio, and PDF 25 MB. The Instagram
docs allow 100 calls per second per account for text and 10 for audio or video.

Media uploads (`message_attachments`) are left out: Meta documents them only on a Facebook Page.

## Errors

| | `retryable` | `maybe_sent` |
| --- | --- | --- |
| Never connected, 429, codes 4, 17, 341, 613, 80002, 80006 | yes | no |
| No answer, any other 5xx, codes 1 and 2, on a write | no | **yes** |
| The same on a read (`GET`) | yes | no |
| Anything else (closed window, blocked, bad token, ...) | only if Meta sets `is_transient` | no |

This is stricter than `openping-whatsapp`, which retries a plain 500 or code 2 on a send: Meta
documents code 1 being returned for messages that were delivered.

## Security

- The token goes only to `graph.facebook.com` and, for downloads, to `*.fbsbx.com` over HTTPS.
  Redirects are never followed. Fetch `profile_pic` URLs with your own client, without the token.
- Importing the package adds a filter to the `httpx` logger that masks secrets in logged Meta URLs.

## Layout

```
src/instagram_sdk/
├── __init__.py   public exports
├── client.py     Instagram (combines the API areas) and exchange_code
├── _base.py      request plumbing: auth, appsecret_proof, pagination, media streaming
├── messages.py   messages and sender actions
├── account.py    accounts, webhook subscriptions, customer profiles
├── errors.py     InstagramError and retry classification
└── webhooks.py   verify_signature, verify_challenge
```

Test (from `python/`): `uv run --isolated --no-project --with-editable . python tests/test_instagram_sdk.py`

## License

Apache-2.0
