import asyncio
import hashlib
import hmac
import json

import httpx

from instagram_sdk import Instagram, InstagramError, iter_media, verify_challenge, verify_signature


def mock(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def fails(awaitable) -> InstagramError:
    try:
        await awaitable
    except InstagramError as error:
        return error
    raise AssertionError("no error raised")


async def read(url: str, handler, **options) -> bytes:
    async with mock(handler) as client:
        return b"".join([c async for c in iter_media(url, client=client, **options)])


async def requests() -> None:
    seen: list[httpx.Request] = []

    def graph(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"message_id": "m1"})

    def body() -> dict:
        return json.loads(seen[-1].content)

    async with mock(graph) as client:
        ig = Instagram("TKN", account_id="ig1", graph_version="v99.0", client=client)
        await ig.me()
        assert str(seen[-1].url) == "https://graph.instagram.com/v99.0/me?fields=user_id%2Cusername"
        assert seen[-1].headers["authorization"] == "Bearer TKN"
        await ig.get_profile("p1")
        assert seen[-1].url.path == "/v99.0/p1"
        await ig.refresh_token()
        assert seen[-1].url.path == "/refresh_access_token" and "TKN" not in str(seen[-1].url)
        assert await ig.send_text("p1", "Hi", reply_to="m0") == {"message_id": "m1"}
        assert seen[-1].url.path == "/v99.0/ig1/messages"
        assert body() == {"recipient": {"id": "p1"}, "message": {"text": "Hi"}, "reply_to": {"mid": "m0"}}
        await ig.send_reaction("p1", "m0", "👍")
        assert body() == {"recipient": {"id": "p1"}, "sender_action": "react", "payload": {"message_id": "m0", "reaction": "👍"}}
        await ig.send_reaction("p1", "m0", None)
        assert body() == {"recipient": {"id": "p1"}, "sender_action": "unreact", "payload": {"message_id": "m0"}}
        await ig.unsubscribe()
        assert (seen[-1].method, seen[-1].url.path) == ("DELETE", "/v99.0/ig1/subscribed_apps")


async def subscribing() -> None:
    tried: list[str] = []

    def picky(request: httpx.Request) -> httpx.Response:
        tried.append(request.url.params["subscribed_fields"])
        known = "message_echoes" not in tried[-1]
        return httpx.Response(200, json={"success": True}) if known else httpx.Response(400, json={"error": {"code": 100}})

    async with mock(picky) as client:
        await Instagram("TKN", account_id="ig1", client=client).subscribe()
        assert len(tried) == 2 and "message_reactions" in tried[1]
        assert (await fails(Instagram("TKN", account_id="ig1", client=client).subscribe("message_echoes"))).code == 100
    async with mock(lambda r: tried.append("x") or httpx.Response(400, json={"error": {"code": 190}})) as client:
        tried.clear()
        assert (await fails(Instagram("TKN", account_id="ig1", client=client).subscribe())).token_expired and len(tried) == 1


async def errors() -> None:
    async def send(handler) -> InstagramError:
        async with mock(handler) as client:
            return await fails(Instagram("TKN", account_id="ig1", client=client).send_text("p1", "Hi"))

    def raises(kind):
        def handler(request):
            raise kind("boom", request=request)
        return handler

    error = await send(lambda r: httpx.Response(400, json={"error": {"code": 10, "error_user_msg": "Too late"}}))
    assert (error.message, error.refused, error.retryable, error.maybe_sent) == ("Too late", True, False, False)
    error = await send(lambda r: httpx.Response(429, json=["not", "an", "object"]))
    assert (error.refused, error.retryable) == (True, True)
    for answer in (lambda r: httpx.Response(503), lambda r: httpx.Response(408), raises(httpx.ReadTimeout)):
        error = await send(answer)
        assert (error.refused, error.retryable, error.maybe_sent) == (False, False, True)
    error = await send(raises(httpx.ConnectError))
    assert (error.refused, error.retryable, error.maybe_sent) == (False, True, False)
    assert not (await send(lambda r: httpx.Response(200, json={"error": {"message": "No"}}))).refused


async def media() -> None:
    def cdn(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        if request.url.path == "/hop":
            return httpx.Response(302, headers={"location": "https://scontent.cdninstagram.com/file"})
        if request.url.path == "/away":
            return httpx.Response(302, headers={"location": "https://evil.test/file"})
        if request.url.path == "/loop":
            return httpx.Response(302, headers={"location": "/loop"})
        if request.url.path == "/gone":
            return httpx.Response(403)
        assert request.url.host != "evil.test"
        return httpx.Response(200, content=b"bytes")

    base = "https://lookaside.fbsbx.com"
    assert await read(f"{base}/hop", cdn, max_bytes=5) == b"bytes"
    for url in ("http://lookaside.fbsbx.com/a", "https://evil.test/a", "https://fbsbx.com.evil.test/a", "https://evilfbsbx.com/a",
                "https://169.254.169.254/", f"{base}:8443/a", "https://u:p@lookaside.fbsbx.com/a", f"{base}:x/a", f"{base}/away",
                f"{base}/loop", f"{base}/gone"):
        assert not (await fails(read(url, cdn))).retryable, url
    assert "size" in (await fails(read(f"{base}/file", cdn, max_bytes=4))).message
    assert (await fails(read(f"{base}/file", lambda r: httpx.Response(500)))).retryable


def webhooks() -> None:
    signature = "sha256=" + hmac.new(b"secret", b"{}", hashlib.sha256).hexdigest()
    assert verify_signature("secret", b"{}", signature)
    for header in ("sha256=bad", None, "sha256=\u00e9"):
        assert not verify_signature("secret", b"{}", header)
    assert not verify_signature("", b"{}", "sha256=" + hmac.new(b"", b"{}", hashlib.sha256).hexdigest())
    setup = {"hub.mode": "subscribe", "hub.verify_token": "v", "hub.challenge": "42"}
    assert verify_challenge(setup, "v") == "42" and verify_challenge(setup, "x") is None
    assert verify_challenge({**setup, "hub.verify_token": ""}, "") is None


async def main() -> None:
    await requests()
    await subscribing()
    await errors()
    await media()
    webhooks()
    print("ok")


if __name__ == "__main__":
    asyncio.run(main())
