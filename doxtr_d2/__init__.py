"""doxtr-d2 -- a Sphinx extension that renders d2 diagrams.

Renders ``.. d2::`` directives via the external ``d2`` binary, with first-class
``doxtr-pdf-layout-core`` integration for flawless light/dark LaTeX->PDF output.
The extension works standalone (the theme-core dependency is soft/optional);
dark-palette integration lights up automatically when the core is importable.

Module layout (each is independently replaceable by a child theme):

- :mod:`doxtr_d2.directive` -- the ``.. d2::`` directive.
- :mod:`doxtr_d2.nodes` -- the ``d2node`` and per-builder visitors.
- :mod:`doxtr_d2.render` -- the d2 subprocess pipeline (caching, atomic writes).
- :mod:`doxtr_d2.formats` -- per-builder output-format resolution.
- :mod:`doxtr_d2.links` -- ``:ref:``/``:xlink:``/URI link handling.
- :mod:`doxtr_d2.darkmode` -- soft theme-core integration + d2 theme-overrides.
- :mod:`doxtr_d2.errors` -- :class:`~doxtr_d2.errors.D2Error`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from sphinx.util import logging as sphinx_logging

from . import confluence, darkmode, static_expand
from .directive import D2Directive
from .errors import D2Error
from .formats import DEFAULT_BUILDER_FORMATS
from .nodes import (
    d2node,
    html_visit_d2node,
    latex_visit_d2node,
    man_visit_d2node,
    text_visit_d2node,
    texinfo_visit_d2node,
)

__version__ = "0.6.0"

__all__ = ["setup", "__version__", "D2Error", "d2node", "D2Directive"]

logger = sphinx_logging.getLogger(__name__)


def _register_config_values(app: Any) -> None:
    """Register every ``d2_*`` config value (plan §9) with correct types.

    Theme ids are typed ``[int]`` (the mp reference wrongly used ``[bool]``);
    rebuild trigger is ``'env'`` so a config change re-renders diagrams.
    """
    add = app.add_config_value

    # Binary + core rendering options.
    add("d2_binary", "d2", "env", [str])
    add("d2_theme", 0, "env", [int])
    add("d2_dark_theme", 200, "env", [int])
    add("d2_layout", "dagre", "env", [str])
    add("d2_extra_layouts", [], "env", [list])
    add("d2_pad", 100, "env", [int])
    add("d2_sketch", False, "env", [bool])
    add("d2_scale", -1, "env", [float, int])
    add("d2_center", False, "env", [bool])
    add("d2_class", "", "env", [str])
    add("d2_redirect_links_to_blank_page", True, "env", [bool])
    add("d2_animate_interval", 0, "env", [int])
    add("d2_timeout", 120, "env", [int])
    add("d2_fonts", {}, "env", [dict])
    add("d2_multiboard_svg", "interactive", "env", [str])
    add("d2_multiboard_static", "expand", "env", [str])

    # Format control.
    add("d2_builder_formats", {}, "env", [dict])
    add("d2_default_format", "svg", "env", [str])

    # Dark / palette / transparency integration.
    add("d2_transparent", None, "env", [bool, type(None)])
    add("d2_use_theme_core_palette", True, "env", [bool])
    add("d2_match_page_background", True, "env", [bool])
    add("d2_dark_theme_overrides", {}, "env", [dict])
    add("d2_dark_html", False, "env", [bool])

    # Links / LaTeX / Confluence / behavior.
    add("d2_allowed_link_schemes", None, "env", [list, type(None)])
    add("d2_latex_max_width", r"\linewidth", "env", [str])
    add("d2_strict", False, "env", [bool])
    add("d2_confluence_mode", "auto", "env", [str])
    add("d2_confluence_macro", None, "env", [str, type(None)])


def _register_static_assets(app: Any) -> None:
    """Register interactive viewer CSS/JS assets for HTML-family builders only."""
    builder = getattr(app, "builder", None)
    bname = str(getattr(builder, "name", "") or "").lower()
    if bname not in ("html", "dirhtml", "singlehtml", "readthedocs"):
        return

    static_dir = str((Path(__file__).resolve().parent / "static"))
    if hasattr(app.config, "html_static_path"):
        if static_dir not in app.config.html_static_path:
            app.config.html_static_path.append(static_dir)

    app.add_css_file("doxtr-d2-interactive.css")
    app.add_js_file("doxtr-d2-interactive.js")


def setup(app: Any) -> Dict[str, Any]:
    """Sphinx extension entry point."""
    app.add_directive("d2", D2Directive)
    app.add_node(
        d2node,
        html=(html_visit_d2node, None),
        latex=(latex_visit_d2node, None),
        text=(text_visit_d2node, None),
        man=(man_visit_d2node, None),
        texinfo=(texinfo_visit_d2node, None),
    )

    _register_config_values(app)
    app.connect("builder-inited", _register_static_assets)

    # Multi-board level-by-level expansion for static builders (LaTeX/PDF, EPUB,
    # Confluence, Texinfo, PNG-HTML) -- runs before Confluence asset transform.
    static_expand.register(app)

    # Confluence builder support. The confluence builder has no d2node visitor
    # and uploads images as attachments discovered by a pre-translation doctree
    # scan, so a post-transform rewrites d2node -> image for it (no-op for every
    # other builder).
    confluence.register(app)

    # Soft theme-core integration (plan §8). Guarded on ImportError only; a
    # version-skew (core present, symbol missing) is a warning, not silent
    # fallback.
    caps = darkmode.core_capabilities()
    if darkmode.HAVE_CORE:
        missing = [name for name, present in caps.items() if not present]
        if missing:
            logger.warning(
                "doxtr-d2: theme-core present but missing integration APIs %s; "
                "dark-palette integration degraded",
                ", ".join(missing),
            )
        else:
            logger.info("doxtr-d2: theme-core palette integration active")
            # Register the argument-based _dark file swap and append `.d2` to the
            # core's additive swap-extension list (otherwise the swap is dead
            # code -- plan §8.3).
            if darkmode.register_dark_swap_directive is not None:
                try:
                    darkmode.register_dark_swap_directive("d2")
                except (TypeError, ValueError, RuntimeError) as exc:  # pragma: no cover - defensive
                    logger.warning(
                        "doxtr-d2: failed to register _dark swap for d2: %s", exc
                    )
            app.connect(
                "config-inited", darkmode.ensure_d2_swap_extension, priority=910
            )
    else:
        logger.info(
            "doxtr-d2: theme-core not found, using d2_dark_theme fallback"
        )

    # parallel_write_safe is justified by the atomic temp+os.replace writes in
    # render.py (plan §6 step 8).
    return {
        "version": __version__,
        "parallel_read_safe": True,
        "parallel_write_safe": True,
    }
