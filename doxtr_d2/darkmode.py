"""Soft integration with ``doxtr-pdf-layout-core`` for dark-mode d2 diagrams.

d2's ``--dark-theme`` only affects a *browser* in dark mode; a static PDF needs
an explicit theme. So for dark PDF/SVG we compute a custom d2 ``theme-overrides``
block from the theme-core's resolved dark palette and inject it on top of a base
``--theme=<d2_dark_theme>`` (default ``200``). When the core is absent or dark
mode is inactive we fall back to the base dark theme id.

Design notes:

- The core binding is **soft**: guarded on :class:`ImportError` *only* (not a
  bare ``except``) so a version-skew bug surfaces as a warning rather than
  silently degrading to "core absent".
- :func:`build_theme_overrides` is a **total, pure** function: given a context
  dict it emits a complete, self-consistent slot map. It has no side effects and
  no dependency on Sphinx, so it is trivially unit-testable and a child theme can
  reuse or replace it.
- Color math (lerp / luminance) is implemented in-module so the extension works
  standalone; the core's WCAG helpers are reused for the contrast guard *when*
  the core is importable.

The heavier pieces of the plan (§8.3 ``_dark`` file-swap wiring, §8.4
``mark_image_dark_ready``, §8.5 page-background matching) get fleshed out in a
later phase; the entry points they need are defined here so ``__init__.py`` and
the visitors import cleanly.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, Tuple

from sphinx.util import logging as sphinx_logging

logger = sphinx_logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Soft binding to the theme core (ImportError-only, resolved once at import).
# --------------------------------------------------------------------------- #

try:  # pragma: no cover - exercised via presence/absence in the harness
    try:
        import doxtr_theme_core as _core  # noqa: F401
        from doxtr_theme_core import (
            get_dark_mode_context,
            is_dark_mode_active,
            register_dark_swap_directive,
            mark_image_dark_ready,
        )
    except ImportError:
        import doxtr_pdf_layout_core as _core  # noqa: F401
        from doxtr_pdf_layout_core import (
            get_dark_mode_context,
            is_dark_mode_active,
            register_dark_swap_directive,
            mark_image_dark_ready,
        )

    HAVE_CORE = True
except ImportError:
    _core = None  # type: ignore[assignment]
    get_dark_mode_context = None  # type: ignore[assignment]
    is_dark_mode_active = None  # type: ignore[assignment]
    register_dark_swap_directive = None  # type: ignore[assignment]
    mark_image_dark_ready = None  # type: ignore[assignment]
    HAVE_CORE = False

# The four symbols we depend on. Used to detect version skew (core present but a
# symbol missing) so setup() can warn instead of failing silently.
REQUIRED_CORE_SYMBOLS = (
    "get_dark_mode_context",
    "is_dark_mode_active",
    "register_dark_swap_directive",
    "mark_image_dark_ready",
)

# Slots required for a self-consistent override block (plan §8.2).
REQUIRED_SLOTS = ("N1", "N2", "N7", "B1", "B2")


def core_capabilities() -> Dict[str, bool]:
    """Return a per-symbol capability map for the theme-core binding.

    ``{}`` when the core is not importable. When it *is* importable, each of
    :data:`REQUIRED_CORE_SYMBOLS` maps to whether it is present, so setup() can
    log the active integration mode and warn on version skew.
    """
    if not HAVE_CORE:
        return {}
    return {name: getattr(_core, name, None) is not None for name in REQUIRED_CORE_SYMBOLS}


# --------------------------------------------------------------------------- #
# Pure color helpers (stdlib-only so the extension works without the core).
# --------------------------------------------------------------------------- #


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    """Parse ``#RRGGBB`` (or ``#RGB``) into an ``(r, g, b)`` int tuple."""
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) >= 6:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    raise ValueError("not a hex color: %r" % (hex_color,))


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return "#%02X%02X%02X" % (r, g, b)


def lerp_color(a: str, b: str, t: float) -> str:
    """Linear-interpolate between two hex colors in RGB space.

    ``t=0`` returns *a*, ``t=1`` returns *b*. Simple, dependency-free, and
    monotonic in each channel -- sufficient for the neutral/accent ramps the d2
    slot map needs.
    """
    t = max(0.0, min(1.0, t))
    ar, ag, ab = _hex_to_rgb(a)
    br, bg, bb = _hex_to_rgb(b)
    return _rgb_to_hex(
        (ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t)
    )


def darken(hex_color: str, fraction: float) -> str:
    """Darken *hex_color* toward black by *fraction* (0..1)."""
    return lerp_color(hex_color, "#000000", fraction)


def relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance (0..1) of a hex color.

    Reuses the core's implementation when importable so the contrast guard is
    consistent with the rest of the theme; falls back to an in-module sRGB
    computation otherwise.
    """
    if HAVE_CORE:
        try:  # pragma: no cover - depends on core presence
            try:
                from doxtr_theme_core.colors import _get_luminance
            except ImportError:
                from doxtr_pdf_layout_core.utils import _get_luminance

            return _get_luminance(hex_color)
        except (ImportError, AttributeError, TypeError) as exc:
            # Narrow guard (plan §8.1): only treat a missing/renamed/incompatible
            # core helper as "unavailable" and fall back to the in-module sRGB
            # math. A real bug in the core helper (e.g. a bad value) must
            # surface, not be masked as "core absent". ``_get_luminance`` is a
            # private core symbol; if it is renamed this cleanly degrades.
            logger.debug(
                "doxtr-d2: core _get_luminance unavailable (%s); "
                "using in-module luminance",
                exc,
            )
    r, g, b = (c / 255.0 for c in _hex_to_rgb(hex_color))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two hex colors (>=1.0)."""
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# --------------------------------------------------------------------------- #
# The d2 slot mapping (plan §8.2) -- total and pure.
# --------------------------------------------------------------------------- #


def build_theme_overrides(ctx: Dict[str, Any]) -> Dict[str, str]:
    """Build a complete d2 ``theme-overrides`` slot map from a dark-mode context.

    *ctx* mirrors the shape returned by the core's ``get_dark_mode_context``:
    ``{active, palette{primary,secondary,info,success,...,page}, text_color,
    page_color, ...}``. The mapping follows the verified d2 v0.9.0 slot
    semantics (plan §8.2): ``N1``-``N7`` a monotonic text->page neutral ramp
    (``N1`` = light text, ``N7`` = dark page), ``B*`` the primary-accent fills,
    ``AA*``/``AB*`` secondary/tertiary. ``warning``/``danger`` have no d2 slot.

    The function is **total**: it always returns every slot in
    :data:`REQUIRED_SLOTS` plus the recommended set, self-consistent for the
    chosen base. It is pure (no I/O, no Sphinx dependency).

    Returns:
        A ``{slot: "#RRGGBB"}`` dict ready to serialize into a
        ``vars.d2-config.theme-overrides`` block.
    """
    palette = ctx.get("palette") or {}
    text = ctx.get("text_color") or "#DBDBDB"
    page = ctx.get("page_color") or palette.get("page") or "#1A1A1A"
    primary = palette.get("primary") or text
    secondary = palette.get("secondary") or primary
    tertiary = palette.get("success") or palette.get("info") or secondary

    overrides: Dict[str, str] = {
        # Neutral ramp: text (light) -> page (dark). Monotonic by construction.
        "N1": text,
        "N2": lerp_color(text, page, 0.15),
        "N3": lerp_color(text, page, 0.30),
        "N4": lerp_color(text, page, 0.45),
        "N5": lerp_color(text, page, 0.60),
        "N6": lerp_color(text, page, 0.80),
        "N7": page,
        # Primary accent.
        "B1": darken(primary, 0.25),
        "B2": primary,
        "B3": primary,
        "B4": lerp_color(primary, page, 0.35),
        "B5": lerp_color(primary, page, 0.55),
        "B6": lerp_color(primary, page, 0.75),
        # Secondary accent.
        "AA2": secondary,
        "AA4": lerp_color(secondary, page, 0.40),
        "AA5": lerp_color(secondary, page, 0.65),
        # Tertiary accent.
        "AB4": lerp_color(tertiary, page, 0.40),
        "AB5": lerp_color(tertiary, page, 0.65),
    }

    # Contrast guard for label-bearing slots (B2 on B4-B6/N7, AA2 on its fills).
    # If the user's accent is unreadable on the dark page, nudge the label slot
    # toward the text color until it clears a minimum ratio. Kept conservative;
    # a later phase can swap in the core's get_highest_contrast_color.
    _MIN_RATIO = 3.0
    for label_slot, fill_slots in (("B2", ("N7", "B4")), ("AA2", ("N7", "AA4"))):
        color = overrides[label_slot]
        worst_fill = min(fill_slots, key=lambda s: contrast_ratio(color, overrides[s]))
        if contrast_ratio(color, overrides[worst_fill]) < _MIN_RATIO:
            overrides[label_slot] = text

    return overrides


def render_theme_overrides_block(overrides: Dict[str, str]) -> str:
    """Serialize a slot map into a d2 ``vars.d2-config.theme-overrides`` header.

    The returned string is prepended to the original d2 script.
    """
    return render_d2_config_block(theme_overrides=overrides)


def render_d2_config_block(
    *,
    theme_id: Optional[int] = None,
    dark_theme_id: Optional[int] = None,
    theme_overrides: Optional[Dict[str, str]] = None,
    dark_theme_overrides: Optional[Dict[str, str]] = None,
) -> str:
    """Serialize ``vars.d2-config`` header supporting light and dark overrides."""
    inner: list[str] = []
    if theme_id is not None:
        inner.append("    theme-id: %d" % int(theme_id))
    if dark_theme_id is not None:
        inner.append("    dark-theme-id: %d" % int(dark_theme_id))
    if theme_overrides:
        inner.append("    theme-overrides: {")
        for slot, color in theme_overrides.items():
            inner.append('      %s: "%s"' % (slot, color))
        inner.append("    }")
    if dark_theme_overrides:
        inner.append("    dark-theme-overrides: {")
        for slot, color in dark_theme_overrides.items():
            inner.append('      %s: "%s"' % (slot, color))
        inner.append("    }")
    if not inner:
        return ""
    return "\n".join(["vars: {", "  d2-config: {", *inner, "  }", "}"]) + "\n"


# --------------------------------------------------------------------------- #
# Integration entry points (fleshed out in a later phase; safe now).
# --------------------------------------------------------------------------- #


def resolve_dark_context(config: Any) -> Optional[Dict[str, Any]]:
    """Return the core dark-mode context, or ``None`` when unavailable.

    Soft: returns ``None`` if the core is absent or the API is missing (version
    skew), so callers can fall back to the base ``d2_dark_theme`` cleanly.
    """
    if not HAVE_CORE or get_dark_mode_context is None:
        return None
    try:  # pragma: no cover - depends on core presence
        return get_dark_mode_context(config)
    except (ImportError, AttributeError, TypeError) as exc:
        # Narrow guard (plan §8.1): a version-skew in the core API surface
        # degrades to the base dark theme; unexpected errors are not masked.
        logger.debug(
            "doxtr-d2: get_dark_mode_context unavailable (%s); "
            "falling back to base dark theme",
            exc,
        )
        return None


def resolve_theme_dark_context(config: Any) -> Optional[Dict[str, Any]]:
    """Resolve the dark palette context even when active color scheme is ``auto``.

    Tries ``doxtr_theme_core.resolve_theme_palettes`` first so ``auto`` EPUB
    builds obtain the exact same WCAG-checked dark palette as dark builds,
    falling back to ``resolve_dark_context`` or ``get_dark_palette``.
    """
    try:
        from doxtr_theme_core import resolve_theme_palettes

        _, _, dark_pal, _, _, _ = resolve_theme_palettes(config)
        if isinstance(dark_pal, dict) and dark_pal:
            return {
                "active": True,
                "strategy": "invert",
                "palette": dark_pal,
                "page_color": dark_pal.get("page"),
                "text_color": dark_pal.get("text"),
            }
    except (ImportError, AttributeError, TypeError, ValueError) as exc:
        logger.debug("doxtr-d2: resolve_theme_palettes unavailable (%s)", exc)

    ctx = resolve_dark_context(config)
    if ctx and ctx.get("active") and ctx.get("palette"):
        return ctx

    try:
        from doxtr_pdf_layout_core import get_dark_palette

        pal = get_dark_palette(config)
        if isinstance(pal, dict) and pal:
            return {
                "active": True,
                "strategy": "invert",
                "palette": pal,
                "page_color": pal.get("page"),
                "text_color": pal.get("text"),
            }
    except (ImportError, AttributeError, TypeError) as exc:
        logger.debug("doxtr-d2: get_dark_palette unavailable (%s)", exc)
    return ctx


def mark_rendered_image_dark_ready(app: Any, filename: str, *, force: bool = False) -> None:
    """Tell the core its dark image pipeline should skip *filename*."""
    if HAVE_CORE and mark_image_dark_ready is not None:
        try:  # pragma: no cover - depends on core presence
            mark_image_dark_ready(app, filename)
        except (ImportError, AttributeError, TypeError) as exc:
            # Narrow guard (plan §8.1): tolerate a version-skew signature change
            # only; do not mask an unexpected failure from the core call.
            logger.debug(
                "doxtr-d2: mark_image_dark_ready unavailable (%s); skipping",
                exc,
            )
    if app is not None and filename:
        dark_active = bool(force)
        if not dark_active and HAVE_CORE and is_dark_mode_active is not None:
            try:
                dark_active = bool(is_dark_mode_active(getattr(app, "config", None)))
            except (AttributeError, TypeError):
                dark_active = False
        if dark_active:
            env = getattr(app, "env", None)
            if env is not None:
                marked = getattr(env, "_doxtr_dark_substituted", None)
                if not isinstance(marked, set):
                    marked = set(marked or ())
                marked.add(os.path.basename(filename))
                env._doxtr_dark_substituted = marked


def ensure_d2_swap_extension(app: Any, config: Any) -> None:
    """Append ``.d2`` to the core's additive dark-file-swap extension list.

    Registered on ``config-inited`` (priority 910) in :func:`doxtr_d2.setup`.
    Without this, ``register_dark_swap_directive('d2')`` is dead code because
    ``.d2`` is not in the core's default swap extensions (plan §8.3).
    """
    extra = list(getattr(config, "doxtr_dark_file_swap_extra_extensions", []) or [])
    if ".d2" not in extra:
        extra.append(".d2")
        config.doxtr_dark_file_swap_extra_extensions = extra


# --------------------------------------------------------------------------- #
# Injection resolution (wires the pure pieces into the render pipeline).
# --------------------------------------------------------------------------- #


def _deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge *over* onto *base* (dict values recursed; others replaced)."""
    result = dict(base)
    for key, value in over.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _resolved_page_color(config: Any) -> Optional[str]:
    """Return the resolved *light-mode* page color when the core adapts it.

    Read from ``doxtr_adaptation_state['actual_page']`` (the authoritative
    resolved value, set at config-inited priority 900), gated on
    ``active`` -- not the raw ``doxtr_semantic_palette`` (plan §8.5). Returns
    ``None`` when adaptation is inactive or the page is plain white.
    """
    state = getattr(config, "doxtr_adaptation_state", {}) or {}
    if not state.get("active"):
        return None
    page = state.get("actual_page")
    if not page:
        page = (getattr(config, "doxtr_semantic_palette", {}) or {}).get("page")
    if not page or str(page).upper() == "#FFFFFF":
        return None
    return page


def dark_injection_active(builder: Any, config: Any) -> bool:
    """Whether custom dark ``theme-overrides`` should be injected for *builder*.

    Gated to the LaTeX builder by default (``is_dark_mode_active`` is not
    builder-gated in the core, so an HTML build with ``doxtr_dark_mode=1`` would
    otherwise silently darken diagrams). ``d2_dark_html`` opts HTML in. Also
    requires the core present, dark mode active, and
    ``d2_use_theme_core_palette`` (plan §8, decision #2).
    """
    if not HAVE_CORE or is_dark_mode_active is None:
        return False
    if not getattr(config, "d2_use_theme_core_palette", True):
        return False
    builder_name = str(getattr(builder, "name", "") or "").lower()
    if (
        builder_name != "latex"
        and not builder_name.startswith("epub")
        and not getattr(config, "d2_dark_html", False)
    ):
        return False
    try:  # pragma: no cover - depends on core presence
        return bool(is_dark_mode_active(config))
    except (AttributeError, TypeError):
        return False


def resolve_base_theme(node_options: Dict[str, Any], config: Any, *, dark: bool) -> int:
    """Resolve the base d2 ``--theme`` id (light or dark fallback).

    Directive ``:theme:`` / ``:dark_theme:`` beat config ``d2_theme`` /
    ``d2_dark_theme`` (default dark fallback ``200``).
    """
    if dark:
        return int(
            node_options.get("dark_theme", getattr(config, "d2_dark_theme", 200))
        )
    return int(node_options.get("theme", getattr(config, "d2_theme", 0)))


def build_injection(
    builder: Any,
    config: Any,
    node_options: Dict[str, Any],
    *,
    dark_source_swapped: bool = False,
    force_dark: bool = False,
) -> Tuple[str, int]:
    """Resolve the d2 script prefix and base ``--theme`` for a render.

    Returns ``(prefix, base_theme)`` where *prefix* is a
    ``vars.d2-config.theme-overrides`` header (or ``""``) prepended to the
    script, and *base_theme* is the ``--theme`` id to pass to d2.

    - Dark active: base = ``d2_dark_theme``; overrides built from the core
      palette (unless a ``_dark`` file swap already occurred, in which case we
      let the hand-authored file speak for itself -- plan §8.3), then deep-merged
      with the user ``d2_dark_theme_overrides`` escape hatch, then ``N7`` matched
      to the resolved page color when configured.
    - Light: base = ``d2_theme``; the only possible override is the light-mode
      page-background match (plan §8.5) when the core adapts a non-white page.
    """
    dark = True if force_dark else dark_injection_active(builder, config)
    base_theme = resolve_base_theme(node_options, config, dark=dark)

    overrides: Dict[str, str] = {}

    if dark and not dark_source_swapped:
        ctx = (
            resolve_theme_dark_context(config)
            if force_dark
            else resolve_dark_context(config)
        )
        if ctx and ctx.get("active"):
            overrides = build_theme_overrides(ctx)

    # User escape hatch: deep-merge over the generated block (dark path).
    if dark:
        user_overrides = getattr(config, "d2_dark_theme_overrides", {}) or {}
        if user_overrides:
            overrides = _deep_merge(overrides, dict(user_overrides))

    # Page-background match (both light and dark) -- exact N7 match to the
    # resolved page color when the core adapts a non-white page.
    if not force_dark and getattr(config, "d2_match_page_background", True):
        page = _resolved_page_color(config)
        if page:
            overrides["N7"] = page

    prefix = render_theme_overrides_block(overrides) if overrides else ""
    return prefix, base_theme


def build_interactive_html_injection(
    builder: Any,
    config: Any,
    node_options: Dict[str, Any],
    *,
    dark_source_swapped: bool = False,
) -> Tuple[str, int]:
    """Build a dual light+dark ``vars.d2-config`` header for inline HTML SVG.

    When forced dark mode (e.g. ``d2_dark_html=True``) is active, delegates to
    :func:`build_injection`. Otherwise embeds both the light theme (with light
    page-background ``N7`` if adapted) and ``dark-theme-id`` +
    ``dark-theme-overrides`` (derived from ``doxtr-theme-core`` if installed) so
    switching light/dark mode in the browser updates the active diagram board in
    place without resetting drill-down state.
    """
    if dark_injection_active(builder, config):
        return build_injection(
            builder,
            config,
            node_options,
            dark_source_swapped=dark_source_swapped,
        )

    light_theme = resolve_base_theme(node_options, config, dark=False)
    dark_theme = resolve_base_theme(node_options, config, dark=True)

    light_overrides: Dict[str, str] = {}
    if getattr(config, "d2_match_page_background", True):
        page = _resolved_page_color(config)
        if page:
            light_overrides["N7"] = page

    dark_overrides: Dict[str, str] = {}
    if getattr(config, "d2_use_theme_core_palette", True):
        ctx = resolve_theme_dark_context(config)
        if ctx and ctx.get("active") and ctx.get("palette"):
            dark_overrides = build_theme_overrides(ctx)
    user_dark = getattr(config, "d2_dark_theme_overrides", {}) or {}
    if user_dark:
        dark_overrides = _deep_merge(dark_overrides, dict(user_dark))

    prefix = render_d2_config_block(
        theme_id=light_theme,
        dark_theme_id=dark_theme,
        theme_overrides=light_overrides or None,
        dark_theme_overrides=dark_overrides or None,
    )
    return prefix, light_theme
