"""Shared pytest fixtures and lightweight stubs for the doxtr-d2 unit tests.

The tests never require the real ``d2`` binary: ``render.py`` shells out via
``subprocess.run``, which is monkeypatched in :mod:`test_render`. The other
modules are pure or take small stub objects defined here.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


class FakeConfig:
    """A stand-in for Sphinx ``app.config`` carrying ``d2_*`` attributes.

    Unknown attributes read as ``None`` (mirrors Sphinx config for unset values
    the code guards with ``getattr(..., default)``).
    """

    def __init__(self, **values: Any) -> None:
        self.__dict__.update(values)

    def __getattr__(self, name: str) -> Any:  # pragma: no cover - trivial
        return None


class FakeBuilder:
    """Minimal builder stub: a name, a config, and an env."""

    def __init__(
        self,
        name: str = "html",
        config: Optional[FakeConfig] = None,
        env: Any = None,
    ) -> None:
        self.name = name
        self.config = config or FakeConfig()
        self.env = env

    def get_relative_uri(self, from_doc: str, to_doc: str) -> str:
        return "%s.html" % to_doc


class FakeDomain:
    """Stub of the ``std`` domain exposing ``labels``/``anonlabels``."""

    def __init__(
        self,
        labels: Optional[Dict[str, Any]] = None,
        anonlabels: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.labels = labels or {}
        self.anonlabels = anonlabels or {}


class FakeEnv:
    """Stub Sphinx env with a ``std`` domain and a docname registry."""

    def __init__(
        self,
        std: Optional[FakeDomain] = None,
        all_docs: Optional[Dict[str, Any]] = None,
        srcdir: Optional[str] = None,
    ) -> None:
        self._std = std or FakeDomain()
        self.all_docs = all_docs or {}
        self.srcdir = srcdir
        self._doxtr_dark_source_swapped = False

    def get_domain(self, name: str) -> FakeDomain:
        assert name == "std"
        return self._std
