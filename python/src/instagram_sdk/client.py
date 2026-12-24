"""The client."""

from ._base import _Base


class Instagram(_Base):
    """One access token. Pass a shared `client` to pool connections across many sends; without
    one, each call opens and closes its own.

    `ig_id` is the default Instagram professional account; every method that acts on one also
    accepts it as an argument, since one token can cover several accounts."""
