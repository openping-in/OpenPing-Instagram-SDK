import asyncio
import hashlib
import hmac
import json
import logging
from unittest import mock

import httpx

from instagram_sdk import (
    Instagram,
    InstagramError,
    exchange_code,
    verify_challenge,
    verify_signature,
)


def flags(status: int, error: dict | str, method: str = "POST") -> tuple[bool, bool]:
    error = InstagramError(status, {"error": error}, method=method)
    return error.retryable, error.maybe_sent


SAFE, UNSURE, FINAL = (True, False), (False, True), (False, False)


async def test_error_classification() -> None:
    # Throttled: Meta refused it, so a message can be sent again.
    for code in (4, 17, 341, 613, 80002, 80006):
        assert flags(400, {"code": code}) == SAFE, code
    assert flags(429, {}) == SAFE

    # Unknown outcome: only reads may be repeated.
    for status, error in ((500, {}), (502, {}), (503, {}), (504, {}), (500, {"code": 2, "is_transient": True}),
                          (400, {"code": 1, "error_subcode": 1357046})):
        assert flags(status, error) == UNSURE, (status, error)
        assert flags(status, error, "GET") == SAFE, (status, error)

    # Refused for good: outside the window, blocked user, bad token, messaging access off.
    for code, subcode in ((10, 2534022), (551, 1545041), (190, None), (200, 2534041), (368, None)):
        assert flags(400, {"code": code, "error_subcode": subcode}) == FINAL, code
    assert flags(400, {"code": 100, "is_transient": True}) == SAFE

    error = InstagramError(400, {"error": {"code": 10, "error_subcode": 2534022, "message": "raw",
                                           "error_user_msg": "Outside the window"}})
    assert error.detail == {"message": "Outside the window", "title": None, "code": 10,
                            "subcode": 2534022, "retryable": False, "maybe_sent": False}
    assert InstagramError(400, {"error": "not an object"}).message == "Instagram API request failed"


class Graph:
    """A mocked Graph API: records requests, answers every one with `reply`."""

    def __init__(self, reply=None) -> None:
        self.seen: list[httpx.Request] = []
        self.reply = reply or httpx.Response(200, json={"success": True})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        reply = self.reply(request) if callable(self.reply) else self.reply
        if isinstance(reply, Exception):
            raise reply
        return reply

    def client(self, **kwargs) -> Instagram:
        return Instagram("tok", ig_id="ig1", client=self.http, **kwargs)

    @property
    def last(self) -> httpx.Request:
        return self.seen[-1]

    @property
    def body(self) -> dict:
        return json.loads(self.last.content)


async def error_of(call) -> InstagramError:
    try:
        await call
    except InstagramError as error:
        return error
    raise AssertionError("no error")


async def test_request() -> None:
    graph = Graph()
    assert await graph.client().request("POST", "x/y", params={"a": 1}, json={"b": 2}) == {"success": True}
    assert str(graph.last.url) == "https://graph.facebook.com/v27.0/x/y?a=1"
    assert graph.last.headers["authorization"] == "Bearer tok"
    assert graph.body == {"b": 2}
    await graph.client(graph_version="v99.0").request("GET", "x")
    assert graph.last.url.path == "/v99.0/x"

    assert await Graph(httpx.Response(200, json=["proxy"])).client().request("GET", "x") == {}
    error = await error_of(Graph(httpx.Response(200, json={"error": {"code": 100}})).client().request("GET", "x"))
    assert (error.status_code, error.code) == (200, 100)


async def test_redirects_are_errors_and_not_followed() -> None:
    graph = Graph(httpx.Response(307, headers={"location": "https://evil.example/"}))
    graph.http.follow_redirects = True
    error = await error_of(graph.client().request("POST", "ig1/messages", json={}))
    assert error.status_code == 307 and len(graph.seen) == 1


async def test_lost_requests() -> None:
    async def lost(exc: Exception, method: str = "POST") -> tuple[bool, bool]:
        error = await error_of(Graph(lambda _: exc).client().request(method, "ig1/messages"))
        return error.retryable, error.maybe_sent

    for exc in (httpx.ConnectError("refused"), httpx.ConnectTimeout("slow"), httpx.PoolTimeout("busy")):
        assert await lost(exc) == SAFE
    for exc in (httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("closed")):
        assert await lost(exc) == UNSURE
        assert await lost(exc, "get") == SAFE


async def test_appsecret_proof() -> None:
    graph = Graph()
    await graph.client(app_secret="s3").request("GET", "x", params={"a": 1})
    proof = hmac.new(b"s3", b"tok", hashlib.sha256).hexdigest()
    assert dict(graph.last.url.params) == {"a": "1", "appsecret_proof": proof}
    await graph.client().request("GET", "x")
    assert "appsecret_proof" not in graph.last.url.params


async def test_secrets_stay_out_of_logs() -> None:
    lines: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    logger = logging.getLogger("httpx")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        await Graph().client(app_secret="s3").request(
            "GET", "oauth/access_token", params={"client_id": "app1", "client_secret": "hush", "code": "c0de"})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)
    assert len(lines) == 1 and "client_id=app1" in lines[0]
    assert "client_secret=***" in lines[0] and "appsecret_proof=***" in lines[0]
    assert "hush" not in lines[0] and "c0de" not in lines[0]


async def test_paginate() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("after") == "c1":
            return httpx.Response(200, json={"data": [{"id": 2}], "paging": {"cursors": {"after": "c2"}}})
        return httpx.Response(200, json={"data": [{"id": 1}], "paging": {
            "cursors": {"after": "c1"}, "next": "https://n"}})

    graph = Graph(pages)
    items = [i["id"] async for i in graph.client().paginate("x", fields="id", filter={"a": 1}, before=None)]
    assert items == [1, 2] and len(graph.seen) == 2
    assert dict(graph.last.url.params) == {"fields": "id", "filter": '{"a": 1}', "after": "c1"}


MEDIA_URL = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1&signature=s"


async def test_media_download() -> None:
    graph = Graph(httpx.Response(200, content=b"bytes"))
    assert await graph.client().download_media(MEDIA_URL, max_bytes=5) == b"bytes"
    assert str(graph.last.url) == MEDIA_URL
    assert graph.last.headers["authorization"] == "Bearer tok"

    assert "size limit" in (await error_of(graph.client().download_media(MEDIA_URL, max_bytes=3))).message

    async def chunks():
        yield b"by"
        yield b"tes"

    # No content-length: stopped mid-stream.
    streamed = Graph(lambda _: httpx.Response(200, content=chunks()))
    assert "size limit" in (await error_of(streamed.client().download_media(MEDIA_URL, max_bytes=3))).message

    moved = Graph(httpx.Response(302, headers={"location": "https://evil.example/"}))
    moved.http.follow_redirects = True
    assert "redirect" in (await error_of(moved.client().download_media(MEDIA_URL))).message
    assert len(moved.seen) == 1
    gone = await error_of(Graph(httpx.Response(404)).client().download_media(MEDIA_URL))
    assert gone.status_code == 404 and not gone.retryable


async def test_token_never_goes_to_untrusted_media_hosts() -> None:
    graph = Graph()
    for url in ("https://evil.example/f", "http://lookaside.fbsbx.com/f", "https://evilfbsbx.com/f",
                "https://lookaside.fbsbx.com.evil.example/f", "https://lookaside.fbsbx.com:8443/f",
                "https://user:pw@lookaside.fbsbx.com/f", "https://evil.example/?x=.fbsbx.com",
                "https://evil.example#.fbsbx.com", "https://evil.example\\.fbsbx.com/f",
                "https://lookaside.fbsbx.com:bad/f", "https://[bad", "not a url", ""):
        assert "Untrusted" in (await error_of(graph.client().download_media(url))).message, url
    assert not graph.seen


async def test_verify_signature() -> None:
    def sign(secret: bytes) -> str:
        return "sha256=" + hmac.new(secret, b"{}", hashlib.sha256).hexdigest()

    assert verify_signature("secret", b"{}", sign(b"secret"))
    assert not verify_signature("secret", b"{ }", sign(b"secret"))
    assert not verify_signature("", b"{}", sign(b""))
    for header in (None, "", "sha256=bad", "sha256=\u00e9", sign(b"other")):
        assert not verify_signature("secret", b"{}", header)


async def test_verify_challenge() -> None:
    params = {"hub.mode": "subscribe", "hub.verify_token": "v", "hub.challenge": "42"}
    assert verify_challenge(params, "v") == "42"
    assert verify_challenge(params, "x") is None
    assert verify_challenge({**params, "hub.mode": "other"}, "v") is None
    assert verify_challenge({**params, "hub.verify_token": ""}, "") is None


async def test_exchange_code() -> None:
    async def exchange(graph: Graph, **kwargs) -> str:
        with mock.patch("instagram_sdk.client.httpx.AsyncClient", lambda **_: graph.http):
            return await exchange_code("c0de", app_id="app1", app_secret="s3", **kwargs)

    graph = Graph(httpx.Response(200, json={"access_token": "tok"}))
    assert await exchange(graph) == "tok"
    assert graph.last.method == "GET" and graph.last.url.path == "/v27.0/oauth/access_token"
    assert dict(graph.last.url.params) == {"client_id": "app1", "client_secret": "s3", "code": "c0de"}

    graph = Graph(httpx.Response(200, json={"access_token": "tok"}))
    await exchange(graph, redirect_uri="https://app.example/cb")
    assert graph.last.url.params["redirect_uri"] == "https://app.example/cb"
    assert "no access token" in (await error_of(exchange(Graph()))).message


async def test_list_accounts() -> None:
    graph = Graph()
    await graph.client().list_accounts()
    assert graph.last.method == "GET"
    assert str(graph.last.url) == (
        "https://graph.facebook.com/v27.0/me/assigned_instagram_accounts?fields=id%2Cusername")
    await graph.client().list_accounts(limit=5, after="c1")
    assert dict(graph.last.url.params) == {"fields": "id,username", "limit": "5", "after": "c1"}


async def test_subscriptions() -> None:
    graph = Graph()
    await graph.client().subscribe(["messages", "messaging_seen"])
    assert graph.last.method == "POST" and graph.last.url.path == "/v27.0/ig1/subscribed_apps"
    assert dict(graph.last.url.params) == {"subscribed_fields": "messages,messaging_seen"}
    await graph.client().unsubscribe(ig_id="ig2")
    assert graph.last.method == "DELETE" and graph.last.url.path == "/v27.0/ig2/subscribed_apps"


async def test_get_user_profile() -> None:
    graph = Graph()
    await graph.client().get_user_profile("u1")
    assert graph.last.method == "GET" and graph.last.url.path == "/v27.0/u1"
    assert graph.last.url.params["fields"] == (
        "name,username,profile_pic,is_verified_user,follower_count,"
        "is_user_follow_business,is_business_follow_user")
    await graph.client().get_user_profile("u1", fields="name")
    assert graph.last.url.params["fields"] == "name"


async def test_send() -> None:
    graph = Graph(httpx.Response(200, json={"recipient_id": "u1", "message_id": "m1"}))
    ig = graph.client()
    heart = {"attachment": {"type": "like_heart"}}
    assert (await ig.send("u1", heart))["message_id"] == "m1"
    assert str(graph.last.url) == "https://graph.facebook.com/v27.0/ig1/messages"
    assert graph.last.method == "POST" and graph.last.headers["authorization"] == "Bearer tok"
    assert graph.body == {"recipient": {"id": "u1"}, "message": heart}

    await ig.send("u1", heart, reply_to="m0", ig_id="ig2", timeout=5)
    assert graph.last.url.path == "/v27.0/ig2/messages"
    assert graph.body == {"recipient": {"id": "u1"}, "message": heart, "reply_to": {"mid": "m0"}}
    assert graph.last.extensions["timeout"]["read"] == 5


async def test_send_text() -> None:
    graph = Graph()
    await graph.client().send_text("u1", "h\u00e9 \U0001f44b", reply_to="m0")
    assert graph.body == {"recipient": {"id": "u1"}, "message": {"text": "h\u00e9 \U0001f44b"},
                          "reply_to": {"mid": "m0"}}


async def test_send_media() -> None:
    graph = Graph()
    await graph.client().send_media("u1", "video", "https://x/y.mp4")
    assert graph.body == {"recipient": {"id": "u1"}, "message": {
        "attachment": {"type": "video", "payload": {"url": "https://x/y.mp4"}}}}
    assert graph.last.extensions["timeout"]["read"] == 90


async def test_mark_seen() -> None:
    graph = Graph()
    await graph.client().mark_seen("u1")
    assert graph.last.method == "POST" and graph.last.url.path == "/v27.0/ig1/messages"
    assert graph.body == {"recipient": {"id": "u1"}, "sender_action": "mark_seen"}


async def test_set_typing() -> None:
    graph = Graph()
    await graph.client().set_typing("u1")
    assert graph.body == {"recipient": {"id": "u1"}, "sender_action": "typing_on"}
    await graph.client().set_typing("u1", False, ig_id="ig2")
    assert graph.body["sender_action"] == "typing_off" and graph.last.url.path == "/v27.0/ig2/messages"


async def main() -> None:
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            await test()
            print(f"{name} ok")


if __name__ == "__main__":
    asyncio.run(main())
