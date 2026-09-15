"""Error types for the doxtr-d2 extension."""

from __future__ import annotations

from sphinx.errors import SphinxError


class D2Error(SphinxError):
    """Raised when the ``d2`` binary fails, is missing, or times out.

    A :class:`~sphinx.errors.SphinxError` subclass so that Sphinx formats it
    consistently. The builder visitors catch this, log a warning, and skip the
    node unless ``d2_strict`` is set (in which case it propagates and aborts the
    build).
    """

    category = "d2 error"
