"""Checks for the requests Meta sends to your webhook."""

import hashlib
import hmac


def verify_signature(app_secret: str, body: bytes, signature_header: str | None) -> bool:
    """Check a webhook's `X-Hub-Signature-256` header against the raw request body. Use the Meta
    app's secret, not the Instagram app's."""
    # An empty secret would accept a signature anyone can compute.
    if not app_secret or not signature_header:
        return False
    expected = "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    # Bytes: compare_digest raises TypeError on non-ASCII strings from the header.
    return hmac.compare_digest(expected.encode(), signature_header.encode())
