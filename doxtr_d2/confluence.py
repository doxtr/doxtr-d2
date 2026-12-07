"""Confluence builder support for d2 diagrams."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional, Tuple

from docutils import nodes as docutils_nodes
from sphinx.util import logging as sphinx_logging

from . import formats
from .nodes import _read_script, _render_to_image, d2node

logger = sphinx_logging.getLogger(__name__)

# Confluence's storage format embeds raster/vector attachments as well as
# native D2 macros when a Confluence D2 macro plugin is installed.
_CONFLUENCE_EMBEDDABLE = frozenset({"png", "svg"})


def _detect_d2_confluence_caps(app_or_cfg: Any, config: Any) -> Tuple[Optional[str], bool]:
    """Return ``(macro_name, supports_svg)`` for Confluence output."""
    explicit_macro = getattr(config, "d2_confluence_macro", None) if config else None
    macro_name = str(explicit_macro).strip() if isinstance(explicit_macro, str) and explicit_macro.strip() else None

    try:
        from doxtr_theme_core.confluence import detect_confluence_capabilities

        caps = detect_confluence_capabilities(app_or_cfg or config)
        if not macro_name:
            macro_name = caps.macro_for("d2")
        return macro_name, bool(caps.supports_svg)
    except ImportError:
        if config is None:
            return macro_name, True
        if not macro_name:
            plugins = getattr(config, "doxtr_confluence_plugins", {}) or {}
            if isinstance(plugins, dict):
                val = plugins.get("d2")
                if isinstance(val, str) and val.strip():
                    macro_name = val.strip()
        svg_flag = getattr(config, "doxtr_confluence_svg", "auto")
        supports_svg = True
        if isinstance(svg_flag, bool):
            supports_svg = svg_flag
        elif isinstance(svg_flag, str) and svg_flag.strip().lower() in {"false", "0", "off", "no"}:
            supports_svg = False
        return macro_name, supports_svg


def _build_d2_macro_xml(script: str, *, macro_name: str) -> str:
    """Build Confluence Storage XHTML for a D2 macro plugin."""
    try:
        from doxtr_theme_core.confluence import build_d2_confluence_macro

        return str(build_d2_confluence_macro(script, macro_name=macro_name))
    except ImportError:
        safe_body = script.replace("]]>", "]]]]><![CDATA[>")
        return (
            f'<ac:structured-macro ac:name="{macro_name}" ac:schema-version="1">'
            f"<ac:plain-text-body><![CDATA[{safe_body}]]></ac:plain-text-body>"
            "</ac:structured-macro>"
        )


class ConfluenceD2PostTransform:
    """Replace every ``d2node`` with a rendered ``image`` or Confluence macro node."""


def register(app: Any) -> None:
    """Register the Confluence d2 post-transform on *app*."""
    try:
        from sphinx.transforms.post_transforms import SphinxPostTransform
    except Exception:  # pragma: no cover - defensive (very old Sphinx)
        logger.verbose(
            "doxtr-d2: SphinxPostTransform unavailable; "
            "Confluence d2 rendering disabled"
        )
        return

    class _ConfluenceD2PostTransform(SphinxPostTransform):
        # Confluence and its single-page variant only; all other builders keep
        # their native d2node translator visitors.
        builders = ("confluence", "singleconfluence")
        # After reference resolution, before the builder's asset preprocessing.
        default_priority = 400

        def run(self, **kwargs: Any) -> None:
            app_obj = getattr(self.env, "_app", None) or self.app
            builder = app_obj.builder
            for node in list(self.document.findall(d2node)):
                _convert_node(node, builder, app=app_obj)

    app.add_post_transform(_ConfluenceD2PostTransform)


def _convert_node(node: d2node, builder: Any, *, app: Any = None) -> None:
    """Render *node* to a Confluence D2 macro, standalone SVG, or PNG ``image``."""
    config = getattr(builder, "config", None)
    app_obj = app or getattr(builder, "_app", None) or getattr(builder, "app", None)
    mode = str(getattr(config, "d2_confluence_mode", "auto") or "auto").strip().lower()
    macro_name, supports_svg = _detect_d2_confluence_caps(app_obj or config, config)

    options = node.get("options", {}) or {}
    # 1. Native D2 Confluence macro when configured/detected (skip pre-rendered boards)
    if (
        mode in {"auto", "macro"}
        and macro_name
        and not node.get("pre_rendered_file")
        and not options.get("format")
    ):
        try:
            script = _read_script(node)
        except OSError:
            script = ""
        if script.strip():
            storage_xml = _build_d2_macro_xml(
                script,
                macro_name=macro_name,
            )
            node.replace_self(docutils_nodes.raw("", storage_xml, format="confluence_storage"))
            return

    # 2. Image attachment fallback/mode: respect explicit :format: / d2_builder_formats,
    # otherwise upgrade to crisp SVG whenever Confluence supports SVG.
    user_map = (getattr(config, "d2_builder_formats", {}) or {}) if config else {}
    has_explicit_fmt = bool(options.get("format")) or (builder.name in user_map)
    fmt = formats.resolve_format(builder.name, options, config)
    if mode == "png" and not options.get("format"):
        fmt = "png"
    elif mode == "svg" and not options.get("format"):
        fmt = "svg"
    elif not has_explicit_fmt and mode == "auto" and supports_svg:
        fmt = "svg"

    if fmt not in _CONFLUENCE_EMBEDDABLE:
        fmt = "png"

    out_name = node.get("pre_rendered_file") or _render_to_image(node, builder, fmt)
    if out_name is None:
        node.parent.remove(node)
        return

    if fmt == "svg" and getattr(builder, "outdir", None) and getattr(builder, "imagedir", None):
        svg_path = Path(str(builder.outdir)) / str(builder.imagedir) / str(out_name)
        if svg_path.is_file():
            try:
                from doxtr_theme_core.confluence import prepare_standalone_svg

                normalized = prepare_standalone_svg(svg_path.read_text(encoding="utf-8"))
                svg_path.write_text(normalized, encoding="utf-8")
            except ImportError:
                pass

    uri = os.path.join(builder.imagedir, out_name).replace(os.sep, "/")

    image = docutils_nodes.image(uri=uri)
    if options.get("alt"):
        image["alt"] = options["alt"]
    if options.get("align"):
        image["align"] = options["align"]
    if options.get("width"):
        image["width"] = options["width"]
    if options.get("class"):
        css_class = options["class"]
        image["classes"] = (
            [css_class] if isinstance(css_class, str) else list(css_class)
        )

    node.replace_self(image)
