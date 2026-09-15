"""The ``d2node`` doctree node and its per-builder visitors.

The visitors are thin: they resolve the output format (``formats.py``), assemble
the final d2 script (reading the file or inline content, applying link rewriting
and dark-theme injection), call :func:`doxtr_d2.render.render_backend` (which
defaults to :func:`doxtr_d2.render.render_d2` but is the single seam a child
theme reassigns to replace all rendering), and emit the
builder-appropriate markup. All the heavy lifting lives in the dedicated
modules, so a child theme can override any single stage -- or the visitors
themselves via ``app.add_node`` overrides -- without rewriting the pipeline.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, Tuple

from docutils import nodes as docutils_nodes
from sphinx.util import logging as sphinx_logging

from . import darkmode, formats, links, render
from .errors import D2Error

logger = sphinx_logging.getLogger(__name__)


class d2node(docutils_nodes.General, docutils_nodes.Element):
    """Doctree node representing one d2 diagram.

    Carries the source (``d2_script`` inline or ``d2_file`` path), the resolved
    directive ``options``, and bookkeeping (``docname``, ``lineno``). Rendering
    is deferred to the builder visitors.
    """


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _read_script(node: d2node) -> str:
    """Return the raw d2 script text for *node* (inline or file)."""
    if node.get("source") == "file":
        path = node["d2_file"]
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    return node.get("d2_script", "")


def _merge_options(node: d2node, config: Any) -> Dict[str, Any]:
    """Merge directive options over ``d2_*`` config defaults.

    Directive value beats config. Only render-affecting keys are included; the
    result is both the argv source and part of the render cache key. The base
    ``theme`` is resolved separately by :func:`doxtr_d2.darkmode.build_injection`
    (light vs dark fallback) and set by the caller, so it is intentionally
    omitted here.
    """
    opts = dict(node.get("options", {}))
    merged: Dict[str, Any] = {
        "layout": opts.get("layout", getattr(config, "d2_layout", "dagre")),
        "pad": opts.get("pad", getattr(config, "d2_pad", 100)),
        "sketch": opts.get("sketch", getattr(config, "d2_sketch", False)),
        "scale": opts.get("scale", getattr(config, "d2_scale", -1)),
        "center": opts.get("center", getattr(config, "d2_center", False)),
        "animate_interval": opts.get(
            "animate_interval", getattr(config, "d2_animate_interval", 0)
        ),
    }
    if opts.get("target") is not None:
        merged["target"] = opts["target"]
    return merged


def _build_final_script(
    node: d2node, builder: Any, fmt: str
) -> Tuple[bytes, Dict[str, Any]]:
    """Assemble the exact stdin bytes for d2 and the resolved render options.

    Runs the pipeline in the order the plan requires (§6): read the script,
    rewrite ``link:`` fields for the active builder (§7), inject the dark/
    page-background ``theme-overrides`` header and resolve the base ``--theme``
    (§8), then adapt the options for multi-board single-file output (§6 step 7).

    Returns ``(stdin_bytes, resolved_options)`` where *resolved_options* already
    carries the resolved ``theme`` and any multi-board ``target``/animate.
    """
    config = builder.config
    script = _read_script(node)

    # 1. Link rewriting (§7).
    rewritten, warnings = links.rewrite_links(
        script,
        docname=node.get("docname"),
        builder=builder,
        config=config,
    )
    for warning in warnings:
        logger.warning(
            warning, location=(node.get("docname"), node.get("lineno"))
        )
    script = rewritten

    # 2. Dark / page-background injection + base theme (§8).
    node_options = node.get("options", {})
    dark_swapped = bool(
        getattr(builder.env, "_doxtr_dark_source_swapped", False)
    )
    prefix, base_theme = darkmode.build_injection(
        builder, config, dict(node_options), dark_source_swapped=dark_swapped
    )
    if prefix:
        script = prefix + script

    resolved = _merge_options(node, config)
    resolved["theme"] = base_theme

    # 3. Multi-board single-file adaptation (§6 step 7).
    resolved, mb_warning = formats.resolve_multiboard(
        script, fmt, resolved, config
    )
    if mb_warning:
        logger.warning(
            mb_warning, location=(node.get("docname"), node.get("lineno"))
        )

    return script.encode("utf-8"), resolved


def _render_to_image(node: d2node, builder: Any, fmt: str) -> Optional[str]:
    """Render *node* to *fmt* and return the image path relative to the image dir.

    Returns ``None`` (and logs a warning) on a d2 failure unless ``d2_strict``
    is set, in which case the :class:`D2Error` propagates.
    """
    config = builder.config
    location = (node.get("docname"), node.get("lineno"))

    # Validate a per-directive :format: against the active builder now that the
    # builder is known (plan §10). An invalid combination (e.g. pdf/gif on an
    # HTML-family builder) is a warning; the visitor has already picked a safe
    # fallback *fmt*, so we degrade gracefully rather than aborting.
    directive_format = node.get("options", {}).get("format")
    if directive_format:
        fmt_error = formats.validate_directive_format(directive_format, builder.name)
        if fmt_error:
            if getattr(config, "d2_strict", False):
                raise D2Error(fmt_error)
            logger.warning(
                "%s; falling back to %r", fmt_error, fmt, location=location
            )

    stdin_bytes, resolved = _build_final_script(node, builder, fmt)

    # Validate the resolved layout engine against the allowed set (plan §9).
    layout_error = formats.validate_layout(resolved.get("layout"), config)
    if layout_error:
        if getattr(config, "d2_strict", False):
            raise D2Error(layout_error)
        logger.warning(
            "%s; falling back to the default layout", layout_error, location=location
        )
        resolved.pop("layout", None)

    image_dir = os.path.join(builder.outdir, builder.imagedir)
    cwd = (
        os.path.dirname(node["d2_file"])
        if node.get("source") == "file"
        else builder.srcdir
    )

    # SVG links get target="_blank" post-processing on the temp file before the
    # atomic replace (plan §6 step 8). Only relevant for interactive SVG.
    post_process = None
    if fmt == "svg" and getattr(config, "d2_redirect_links_to_blank_page", True):
        post_process = links.redirect_links_to_blank_page

    try:
        out_name = render.render_backend(
            stdin_bytes,
            fmt,
            resolved,
            image_dir,
            binary=getattr(config, "d2_binary", "d2"),
            fonts=getattr(config, "d2_fonts", {}) or {},
            timeout=getattr(config, "d2_timeout", 120),
            cwd=cwd,
            post_process=post_process,
        )
    except D2Error as exc:
        if getattr(config, "d2_strict", False):
            raise
        logger.warning(
            "d2 render failed: %s", exc,
            location=location,
        )
        return None

    # Tell the core its raster dark pipeline can skip this natively-rendered
    # image (true no-op for svg/pdf and in light builds). Pass the Sphinx app
    # (not env.app). ``builder._app`` avoids the ``builder.app`` deprecation
    # warning (removed in Sphinx 11) that would otherwise trip ``-W`` builds;
    # fall back to the public accessor on older Sphinx that lacks ``_app``.
    app = getattr(builder, "_app", None) or getattr(builder, "app", None)
    darkmode.mark_rendered_image_dark_ready(app, out_name)

    return out_name


def _image_uri(builder: Any, out_name: str) -> str:
    """URI for the image relative to the current document (HTML)."""
    imgpath = getattr(builder, "imgpath", None)
    if imgpath:
        return os.path.join(imgpath, out_name)
    return os.path.join(builder.imagedir, out_name)


# --------------------------------------------------------------------------- #
# HTML / epub-as-html
# --------------------------------------------------------------------------- #


def html_visit_d2node(self, node: d2node) -> None:
    """Render to svg/png and emit an ``<object>`` (svg) or ``<img>`` (raster)."""
    builder = self.builder
    fmt = formats.resolve_format(builder.name, node.get("options", {}), builder.config)

    # HTML-family can only embed svg/png; fall back if a non-embeddable format
    # was resolved (belt-and-suspenders; directive already validates :format:).
    if fmt not in formats.HTML_FORMATS:
        fmt = builder.config.d2_default_format
        if fmt not in formats.HTML_FORMATS:
            fmt = "svg"

    out_name = _render_to_image(node, builder, fmt)
    if out_name is None:
        raise docutils_nodes.SkipNode

    uri = _image_uri(builder, out_name)
    options = node.get("options", {})
    alt = options.get("alt", "")
    css_class = options.get("class") or []
    if isinstance(css_class, str):
        css_class = [css_class]
    class_attr = (' class="%s"' % " ".join(css_class)) if css_class else ""

    align = options.get("align")
    if align:
        self.body.append('<div class="align-%s">' % align)

    if fmt == "svg":
        # <object> keeps SVG interactivity (links); alt text is the fallback.
        self.body.append(
            '<object type="image/svg+xml" data="%s"%s>%s</object>'
            % (self.encode(uri), class_attr, self.encode(alt))
        )
    else:
        self.body.append(
            '<img src="%s" alt="%s"%s />'
            % (self.encode(uri), self.encode(alt), class_attr)
        )

    if align:
        self.body.append("</div>")

    raise docutils_nodes.SkipNode


# --------------------------------------------------------------------------- #
# LaTeX
# --------------------------------------------------------------------------- #


def _latex_width(width: Optional[str], config: Any) -> str:
    """Translate a directive ``:width:`` (incl. ``%``) to a LaTeX length.

    Falls back to ``d2_latex_max_width`` (default ``\\linewidth``). A raw d2 PDF
    (~203mm) overflows the text block, so a width cap is mandatory.
    """
    default = getattr(config, "d2_latex_max_width", r"\linewidth")
    if not width:
        return default
    width = str(width).strip()
    if width.endswith("%"):
        try:
            frac = float(width[:-1]) / 100.0
            return r"%.4f\linewidth" % frac
        except ValueError:
            return default
    return width


def latex_visit_d2node(self, node: d2node) -> None:
    """Render to PDF and emit a width-capped ``\\sphinxincludegraphics``."""
    builder = self.builder
    # LaTeX always resolves to a page-embeddable vector; force pdf unless a
    # per-directive/format override picked something else valid.
    fmt = formats.resolve_format(builder.name, node.get("options", {}), builder.config)
    if fmt not in ("pdf", "png"):
        fmt = "pdf"

    out_name = _render_to_image(node, builder, fmt)
    if out_name is None:
        raise docutils_nodes.SkipNode

    options = node.get("options", {})
    width = _latex_width(options.get("width"), builder.config)
    align = options.get("align")

    # Image path relative to the LaTeX output dir's image dir.
    rel = os.path.join(builder.imagedir, out_name).replace(os.sep, "/")

    include = (
        r"\sphinxincludegraphics[width=%s,height=0.9\textheight,keepaspectratio]{%s}"
        % (width, rel)
    )

    if align == "center":
        self.body.append("\n\\begin{center}\n%s\n\\end{center}\n" % include)
    elif align == "left":
        self.body.append("\n{\\raggedright %s\\par}\n" % include)
    elif align == "right":
        self.body.append("\n{\\raggedleft %s\\par}\n" % include)
    else:
        self.body.append("\n%s\n" % include)

    raise docutils_nodes.SkipNode


# --------------------------------------------------------------------------- #
# text / man (placeholder) and texinfo (best-effort raster)
# --------------------------------------------------------------------------- #


def _placeholder(self, node: d2node) -> None:
    alt = node.get("options", {}).get("alt", "")
    self.add_text("[d2 diagram: %s]" % (alt or "diagram"))
    raise docutils_nodes.SkipNode


def text_visit_d2node(self, node: d2node) -> None:
    """Emit a ``[d2 diagram: <alt>]`` text placeholder (no image)."""
    _placeholder(self, node)


def man_visit_d2node(self, node: d2node) -> None:
    """Emit a ``[d2 diagram: <alt>]`` man-page placeholder (no image)."""
    _placeholder(self, node)


def texinfo_visit_d2node(self, node: d2node) -> None:
    """Render a PNG raster and emit ``@image`` (best-effort; mp marks untested)."""
    # Info cannot embed vectors; render a raster. Best-effort (mp marks this
    # path untested) -- fall back to a placeholder on failure.
    builder = self.builder
    try:
        out_name = _render_to_image(node, builder, "png")
    except D2Error:
        out_name = None
    if out_name is None:
        _placeholder(self, node)
        return
    alt = node.get("options", {}).get("alt", "")
    rel = os.path.join(builder.imagedir, out_name)
    self.body.append("\n@image{%s,,,%s,png}\n" % (rel.rsplit(".", 1)[0], alt))
    raise docutils_nodes.SkipNode
