"""Errors raised by the client, and how to tell whether a request is safe to resend."""

import httpx

# Throttling: Meta refused the call, so nothing was sent. 368 (temporary policy block) is left
# out on purpose: resending into it prolongs the block.
# https://developers.facebook.com/docs/graph-api/guides/error-handling
# https://developers.facebook.com/docs/graph-api/overview/rate-limiting
# https://developers.facebook.com/documentation/business-messaging/messenger-platform/error-codes
RETRYABLE_CODES = frozenset({4, 17, 341, 613, 80002, 80006})

# "Unknown" and "service" errors. Meta documents code 1 coming back for messages that were
# delivered (subcode 1357046), so after a write these don't prove that nothing was sent.
UNCERTAIN_CODES = frozenset({1, 2})


def _classify(status_code: int, error: dict, method: str) -> tuple[bool, bool]:
    """(retryable, maybe_sent)"""
    if status_code == 429 or error.get("code") in RETRYABLE_CODES:
        return True, False
    if status_code >= 500 or error.get("code") in UNCERTAIN_CODES:
        return method == "GET", method != "GET"
    return error.get("is_transient") is True, False


class InstagramError(Exception):
    """A non-2xx response, a 200 carrying an `error` object, or no response at all.

    `retryable`: sending the same request again is safe and may succeed (connection never
    made, 429, a throttling code, or any temporary failure of a read). `maybe_sent`: a write
    went out and its outcome is unknown (no answer, 5xx, or an unknown error), so a message may
    have been delivered; don't resend it blindly. Never both."""

    def __init__(self, status_code: int, payload: dict | None, *, method: str = "GET",
                 retryable: bool | None = None, maybe_sent: bool = False) -> None:
        self.status_code = status_code
        self.payload = payload or {}
        error = self.payload.get("error")
        error = error if isinstance(error, dict) else {}
        self.code = error.get("code")
        if retryable is None:
            retryable, maybe_sent = _classify(status_code, error, method)
        self.retryable = retryable
        self.maybe_sent = maybe_sent
        self.subcode = error.get("error_subcode")
        self.title = error.get("error_user_title")
        # error_user_msg is the human-readable one; `message` is the generic fallback.
        self.message = (error.get("error_user_msg") or error.get("message")
                        or "Instagram API request failed")
        super().__init__(self.message)

    @property
    def detail(self) -> dict:
        return {
            "message": self.message,
            "title": self.title,
            "code": self.code,
            "subcode": self.subcode,
            "retryable": self.retryable,
            "maybe_sent": self.maybe_sent,
        }


def _error(message: str) -> InstagramError:
    return InstagramError(502, {"error": {"message": message}}, retryable=False)


def _unreached(exc: httpx.HTTPError, method: str) -> InstagramError:
    payload = {"error": {"message": f"Could not reach the Graph API: {exc}"}}
    # PoolTimeout: no connection was free, so nothing was sent.
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return InstagramError(502, payload, retryable=True)
    # The request may have reached Meta: only reads are safe to repeat.
    return InstagramError(502, payload, method=method)


def _parse(response: httpx.Response, method: str = "GET") -> dict:
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    # Non-object bodies (e.g. from a proxy) count as empty so they can't escape InstagramError.
    if not isinstance(payload, dict):
        payload = {}
    # 3xx too: redirects aren't followed, and an unsent message must not look sent.
    if response.status_code >= 300 or "error" in payload:
        raise InstagramError(response.status_code, payload, method=method)
    return payload
