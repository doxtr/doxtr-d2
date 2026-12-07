"""Per-builder output-format resolution for d2 diagrams.

This module is the single source of truth for *which* image format a d2 diagram
is rendered to for a given Sphinx builder. Keeping it separate from the render
subprocess logic (``render.py``) and the builder visitors (``nodes.py``) means a
child theme can override format policy without touching rendering, and vice
versa.

The public surface is intentionally small:

- :data:`DEFAULT_BUILDER_FORMATS` -- the built-in builder -> format map.
- :data:`HTML_FAMILY_BUILDERS` / :data:`HTML_FORMATS` -- validation tables.
- :func:`resolve_format` -- resolve the final format for a builder + directive
  options + config.
- :func:`validate_directive_format` -- validate a per-directive ``:format:``
  against the active builder.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Mapping, Optional, Tuple

# Built-in per-builder defaults. Merged *under* ``d2_builder_formats`` so users
# can override any single builder without re-listing the rest.
DEFAULT_BUILDER_FORMATS: Dict[str, str] = {
    "html": "svg",
    "dirhtml": "svg",
    "singlehtml": "svg",
    "epub": "svg",
    "latex": "pdf",
    "confluence": "png",
    "singleconfluence": "png",
}

# Builders whose translator ultimately emits an HTML ``<img>``/``<object>``.
HTML_FAMILY_BUILDERS = frozenset(
    {"html", "dirhtml", "singlehtml", "epub"}
)

# Formats an HTML-family builder can actually embed. ``pdf``/``gif`` in an
# ``<img>`` is not renderable in a browser, so a directive requesting them for
# an HTML builder is rejected in :func:`validate_directive_format`.
HTML_FORMATS = frozenset({"svg", "png"})

# All formats the directive ``:format:`` option accepts (validated per builder).
KNOWN_FORMATS = frozenset({"svg", "png", "pdf", "gif"})


def resolve_format(
    builder_name: str,
    options: Mapping[str, Any],
    config: Any,
) -> str:
    """Resolve the output format for *builder_name*.

    Precedence (highest first):

    1. a per-directive ``:format:`` option (already validated by the directive),
    2. ``config.d2_builder_formats[builder_name]`` (user override),
    3. :data:`DEFAULT_BUILDER_FORMATS[builder_name]` (built-in default),
    4. ``config.d2_default_format`` (fallback for unknown builders).

    Args:
        builder_name: ``app.builder.name`` (e.g. ``"html"``, ``"latex"``).
        options: the resolved directive options (``:format:`` may be present).
        config: the Sphinx ``config`` object.

    Returns:
        A lowercase format string (one of :data:`KNOWN_FORMATS`).
    """
    directive_format = options.get("format")
    if directive_format:
        return directive_format

    user_map: Mapping[str, str] = getattr(config, "d2_builder_formats", {}) or {}
    if builder_name in user_map:
        return user_map[builder_name]

    if builder_name in DEFAULT_BUILDER_FORMATS:
        return DEFAULT_BUILDER_FORMATS[builder_name]

    return getattr(config, "d2_default_format", "svg")


def validate_directive_format(
    fmt: str,
    builder_name: str,
) -> Optional[str]:
    """Validate a per-directive ``:format:`` against the active builder.

    Args:
        fmt: the requested format from the directive.
        builder_name: the active builder name.

    Returns:
        ``None`` if the combination is valid, otherwise a human-readable error
        message describing why it is rejected (the visitor turns this into a
        build warning).
    """
    if fmt not in KNOWN_FORMATS:
        return (
            "unknown d2 :format: %r (expected one of %s)"
            % (fmt, ", ".join(sorted(KNOWN_FORMATS)))
        )
    if builder_name in HTML_FAMILY_BUILDERS and fmt not in HTML_FORMATS:
        return (
            "d2 :format: %r cannot be embedded by the %r builder; "
            "use one of %s"
            % (fmt, builder_name, ", ".join(sorted(HTML_FORMATS)))
        )
    return None


# Layout engines d2 ships with for free (decision #5). A licensed engine such as
# ``tala`` must be opted in via ``d2_extra_layouts`` so a typo'd engine name is
# caught instead of silently handed to d2.
BUILTIN_LAYOUTS = frozenset({"dagre", "elk"})


def validate_layout(layout: Optional[str], config: Any) -> Optional[str]:
    """Validate a resolved layout engine against the allowed set (plan §9).

    The allowed set is :data:`BUILTIN_LAYOUTS` (``dagre``/``elk``) plus any
    engine names the user whitelisted in ``d2_extra_layouts`` (e.g. ``tala``).

    Args:
        layout: the resolved layout engine name (may be ``None``/empty, meaning
            "let d2 decide" -- accepted).
        config: the Sphinx ``config`` object.

    Returns:
        ``None`` if the layout is allowed, otherwise a human-readable error
        message (the caller turns this into a warning + fallback, or a
        :class:`~doxtr_d2.errors.D2Error` under ``d2_strict``).
    """
    if not layout:
        return None
    extra = set(getattr(config, "d2_extra_layouts", []) or [])
    allowed = BUILTIN_LAYOUTS | extra
    if layout not in allowed:
        return (
            "unknown d2 layout engine %r (expected one of %s; add licensed "
            "engines to d2_extra_layouts)"
            % (layout, ", ".join(sorted(allowed)))
        )
    return None


# Detect a multi-board d2 script: ``layers:`` / ``scenarios:`` / ``steps:`` at
# the start of a line (top-level keyword). This drives the multi-board policy
# selection (interactive HTML viewer, static level-by-level expansion, animate).
_MULTIBOARD_RE = re.compile(r"(?m)^\s*(layers|scenarios|steps)\s*:")

# Builders that run our interactive JS/CSS drill-down viewer for SVG diagrams.
INTERACTIVE_SVG_BUILDERS = frozenset(
    {"html", "dirhtml", "singlehtml", "readthedocs"}
)

KNOWN_MULTIBOARD_SVG_POLICIES = frozenset(
    {"interactive", "animate", "root", "expand", "error"}
)


def is_multiboard(script: str) -> bool:
    """Heuristically detect a multi-board d2 script.

    d2 compositions use ``layers``/``scenarios``/``steps`` keys to declare
    boards. A single-board diagram never uses them at top level.
    """
    return bool(_MULTIBOARD_RE.search(script or ""))


def resolve_multiboard_mode(
    script: str,
    fmt: str,
    resolved_options: Mapping[str, Any],
    config: Any,
    builder_name: Optional[str] = None,
) -> str:
    """Return the effective multi-board handling mode.

    Returns one of ``"single"``, ``"interactive"``, ``"expand"``, ``"animate"``,
    ``"root"``, or ``"error"``.
    """
    if not is_multiboard(script):
        return "single"

    target = resolved_options.get("target")
    if target not in (None, "", "*"):
        return "single"

    animate = int(resolved_options.get("animate_interval") or 0)
    explicit_mb = resolved_options.get("multiboard")
    bname = str(builder_name or "").strip().lower()

    if fmt == "gif":
        return "animate"

    if fmt == "svg" and (not bname or bname in INTERACTIVE_SVG_BUILDERS):
        if animate > 0:
            return "animate"
        policy = explicit_mb or getattr(config, "d2_multiboard_svg", None) or "interactive"
        if policy in KNOWN_MULTIBOARD_SVG_POLICIES:
            return policy
        return "interactive"

    # Static / non-interactive formats (LaTeX PDF, EPUB, Confluence, PNG, etc.).
    if explicit_mb in ("expand", "root"):
        return explicit_mb
    if explicit_mb == "error" and fmt == "svg":
        return "error"
    static_policy = getattr(config, "d2_multiboard_static", None) or "expand"
    return "root" if static_policy == "root" else "expand"


def resolve_multiboard(
    script: str,
    fmt: str,
    resolved_options: Dict[str, Any],
    config: Any,
    builder_name: Optional[str] = None,
) -> Tuple[Dict[str, Any], Optional[str]]:
    """Adapt *resolved_options* for multi-board rendering.

    Returns ``(options, warning)``. *options* is a shallow copy with
    ``target``/``animate_interval`` set as needed; *warning* is a human-readable
    string to log (or ``None``).
    """
    options = dict(resolved_options)
    mode = resolve_multiboard_mode(
        script, fmt, options, config, builder_name=builder_name
    )
    if mode == "single":
        return options, None

    animate = int(options.get("animate_interval") or 0)

    if mode == "interactive":
        if options.get("target") == "*":
            options.pop("target", None)
        return options, None

    if mode == "animate":
        if animate <= 0:
            options["animate_interval"] = _DEFAULT_ANIMATE_MS
        return options, None

    if mode == "expand":
        if options.get("target") == "*":
            options.pop("target", None)
        return options, None

    if mode == "error":
        if fmt == "pdf":
            return (
                options,
                "multi-board d2 in LaTeX shows the first board; "
                "set :target: to choose a specific board",
            )
        return (
            dict(options, target=""),
            "multi-board d2 SVG with d2_multiboard_svg='error' and no "
            ":target:/animate; rendering the root board",
        )

    # mode == 'root'
    if fmt == "pdf":
        # A multi-board PDF written with NO --target produces a valid multipage
        # PDF (verified d2 v0.9.0); LaTeX's \includegraphics embeds page 1.
        # Passing --target='' instead errors when root has layer links, so we
        # leave target UNSET here.
        return (
            options,
            "multi-board d2 in LaTeX shows the first board; "
            "set :target: to choose a specific board",
        )
    return dict(options, target=""), None


# Default animated-SVG/GIF frame interval (ms) when a multi-board diagram needs
# one but the user did not supply it.
_DEFAULT_ANIMATE_MS = 1400
