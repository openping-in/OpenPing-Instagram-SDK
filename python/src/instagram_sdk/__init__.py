"""Async client for Instagram messaging: the Instagram API with Instagram Login (graph.instagram.com).

Anything not wrapped here: `await ig.request(method, path, params=..., json=...)`."""

from .client import Instagram
from .errors import InstagramError
from .media import iter_media
from .webhooks import verify_challenge, verify_signature

__all__ = ["Instagram", "InstagramError", "iter_media", "verify_challenge", "verify_signature"]
