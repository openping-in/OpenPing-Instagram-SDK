"""Errors raised by the client, and how to tell whether a request is safe to resend."""

import httpx


class InstagramError(Exception):
    """A non-2xx response, a 200 carrying an `error` object, or no response at all.

    `retryable`: sending the same request again is safe and may succeed. `maybe_sent`: the request
    went out but no answer came back, so a message may have been delivered; don't resend it blindly.
    `refused`: Meta answered no, so nothing was done. `token_expired`: the access token no longer
    works, and its owner has to make a new one."""

    def __init__(self, status_code: int, payload: dict | None = None, *, retryable: bool | None = None,
                 maybe_sent: bool = False) -> None:
        self.status_code = status_code
        self.payload = payload or {}
        error = self.payload.get("error")
        error = error if isinstance(error, dict) else {}
        self.code = error.get("code")
        self.subcode = error.get("error_subcode")
        if retryable is None:
            retryable = status_code in (408, 429) or status_code >= 500 or error.get("is_transient") is True
        self.retryable = retryable
        self.maybe_sent = maybe_sent
        self.message = error.get("error_user_msg") or error.get("message") or f"Instagram answered {status_code}"
        super().__init__(self.message)

    @property
    def refused(self) -> bool:
        return 400 <= self.status_code < 500 and self.status_code != 408

    @property
    def token_expired(self) -> bool:
        return self.code == 190


def _error(message: str) -> InstagramError:
    return InstagramError(502, {"error": {"message": message}}, retryable=False)


def _unreached(exc: httpx.HTTPError, method: str) -> InstagramError:
    payload = {"error": {"message": "Could not reach Instagram"}}
    # PoolTimeout: no connection was free, so nothing was sent.
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return InstagramError(502, payload, retryable=True)
    # The request may have reached Meta: only reads are safe to repeat.
    return InstagramError(502, payload, retryable=method == "GET", maybe_sent=method != "GET")


def _parse(response: httpx.Response, method: str = "GET") -> dict:
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    # Non-object bodies (e.g. from a proxy) count as empty so they can't escape InstagramError.
    if not isinstance(payload, dict):
        payload = {}
    if method != "GET" and response.status_code in (408, 502, 503, 504):
        # It can arrive after Meta already acted on the request.
        raise InstagramError(response.status_code, payload, retryable=False, maybe_sent=True)
    if response.status_code >= 400 or "error" in payload:
        raise InstagramError(response.status_code, payload)
    return payload
