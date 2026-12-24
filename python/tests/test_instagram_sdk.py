import asyncio

from instagram_sdk import InstagramError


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


async def main() -> None:
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            await test()
            print(f"{name} ok")


if __name__ == "__main__":
    asyncio.run(main())
