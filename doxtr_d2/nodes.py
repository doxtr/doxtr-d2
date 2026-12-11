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

from . import boards, darkmode, formats, interactive, links, render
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
    if opts.get("multiboard") is not None:
        merged["multiboard"] = opts["multiboard"]
    return merged


def _resolve_builder_format(builder: Any, node: d2node) -> str:
    """Resolve and normalize the target format for *builder*."""
    bname = str(getattr(builder, "name", "") or "").lower()
    fmt = formats.resolve_format(builder.name, node.get("options", {}), builder.config)
    if bname == "latex":
        if fmt not in ("pdf", "png"):
            return "pdf"
        return fmt
    if bname in ("confluence", "singleconfluence"):
        if fmt not in ("png", "svg"):
            return "png"
        return fmt
    if bname == "texinfo":
        return "png"
    if fmt not in formats.HTML_FORMATS:
        fmt = getattr(builder.config, "d2_default_format", "svg")
        if fmt not in formats.HTML_FORMATS:
            fmt = "svg"
    return fmt


def _multiboard_cache_dir(builder: Any) -> str:
    """Return a cache directory outside ``_images/`` for multi-board trees."""
    doctreedir = getattr(builder, "doctreedir", None)
    if doctreedir:
        return os.path.join(str(doctreedir), "d2-multiboard-cache")
    return os.path.join(str(builder.outdir), ".d2-multiboard-cache")


def _should_emit_dual_dark_variants(node: d2node, builder: Any) -> bool:
    """True when an HTML or EPUB ``auto`` build should emit native light+dark pairs."""
    config = builder.config
    options = node.get("options", {}) or {}
    css_class = options.get("class") or []
    if isinstance(css_class, str):
        css_class = [css_class]

    if darkmode.should_emit_dual_theme_images is not None:
        if darkmode.dark_injection_active(builder, config):
            return False
        return bool(
            darkmode.should_emit_dual_theme_images(builder, config, classes=css_class)
        )

    is_epub = str(getattr(builder, "name", "") or "").lower().startswith("epub")
    if not is_epub:
        return False
    has_epub_core = hasattr(config, "doxtr_epub_dark_images")
    raw_scheme = str(getattr(config, "doxtr_color_scheme", "auto") or "auto").strip().lower()
    is_dark_build = (
        darkmode.dark_injection_active(builder, config)
        or raw_scheme == "dark"
        or bool(getattr(config, "doxtr_dark_mode", False))
    )
    opt_out = bool(
        set(css_class)
        & {"no-auto-image-adapt", "only-light", "only-dark", "doxtr-img-light", "doxtr-img-dark"}
    )
    return bool(
        has_epub_core
        and getattr(config, "doxtr_epub_dark_images", True)
        and raw_scheme == "auto"
        and not is_dark_build
        and not opt_out
    )


def _should_emit_epub_dark_variants(node: d2node, builder: Any) -> bool:
    """Backwards-compatible alias for dual EPUB/HTML variant detection."""
    return _should_emit_dual_dark_variants(node, builder)


def _build_final_script(
    node: d2node, builder: Any, fmt: str, *, force_dark: bool = False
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
    want_dark_sibling = bool(
        (force_dark or darkmode.dark_injection_active(builder, config))
        and node.get("source") == "file"
        and node.get("d2_file")
        and darkmode.find_dark_source_sibling is not None
    )
    dark_sibling_path = (
        darkmode.find_dark_source_sibling(node.get("d2_file"))
        if want_dark_sibling
        else None
    )
    if dark_sibling_path is not None and dark_sibling_path.is_file():
        script = dark_sibling_path.read_text(encoding="utf-8")
        dark_swapped = True
    else:
        script = _read_script(node)
        dark_swapped = bool(
            getattr(builder.env, "_doxtr_dark_source_swapped", False)
        )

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
    prefix, base_theme = darkmode.build_injection(
        builder,
        config,
        dict(node_options),
        dark_source_swapped=dark_swapped,
        force_dark=force_dark,
    )
    if prefix:
        script = prefix + script

    resolved = _merge_options(node, config)
    resolved["theme"] = base_theme

    # 3. Multi-board single-file adaptation (§6 step 7).
    resolved, mb_warning = formats.resolve_multiboard(
        script, fmt, resolved, config, builder_name=getattr(builder, "name", None)
    )
    if mb_warning:
        logger.warning(
            mb_warning, location=(node.get("docname"), node.get("lineno"))
        )

    return script.encode("utf-8"), resolved


def _render_to_image(
    node: d2node,
    builder: Any,
    fmt: str,
    *,
    force_dark: bool = False,
    is_dual_light: bool = False,
) -> Optional[str]:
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

    stdin_bytes, resolved = _build_final_script(node, builder, fmt, force_dark=force_dark)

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
            transparent=darkmode.is_transparent_enabled(config),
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
    darkmode.mark_rendered_image_dark_ready(
        app,
        out_name,
        force=force_dark,
        native_handled=not is_dual_light,
    )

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


def _emit_interactive_html(self, node: d2node) -> bool:
    """Render and emit an inline interactive multi-board viewer if applicable.

    Returns ``True`` if handled as an interactive multi-board viewer, ``False``
    to fall back to normal single-image rendering.
    """
    builder = self.builder
    config = builder.config
    raw_script = _read_script(node)
    merged_opts = _merge_options(node, config)
    mode = formats.resolve_multiboard_mode(
        raw_script, "svg", merged_opts, config, builder_name=builder.name
    )
    if mode != "interactive":
        return False

    location = (node.get("docname"), node.get("lineno"))
    directive_format = (node.get("options", {}) or {}).get("format")
    if directive_format and not node.get("_d2_format_validated"):
        fmt_error = formats.validate_directive_format(directive_format, builder.name)
        if fmt_error:
            if getattr(config, "d2_strict", False):
                raise D2Error(fmt_error)
            logger.warning("%s; falling back to 'svg'", fmt_error, location=location)

    rewritten, warnings = links.rewrite_links(
        raw_script,
        docname=node.get("docname"),
        builder=builder,
        config=config,
    )
    for warning in warnings:
        logger.warning(warning, location=location)

    node_options = dict(node.get("options", {}) or {})
    dark_swapped = bool(getattr(builder.env, "_doxtr_dark_source_swapped", False))
    prefix, base_theme = darkmode.build_interactive_html_injection(
        builder,
        config,
        node_options,
        dark_source_swapped=dark_swapped,
    )
    final_script = (prefix + rewritten) if prefix else rewritten

    resolved = _merge_options(node, config)
    resolved["theme"] = base_theme
    resolved.pop("target", None)
    resolved.pop("animate_interval", None)

    layout_error = formats.validate_layout(resolved.get("layout"), config)
    if layout_error:
        if getattr(config, "d2_strict", False):
            raise D2Error(layout_error)
        logger.warning(
            "%s; falling back to the default layout", layout_error, location=location
        )
        resolved.pop("layout", None)

    cwd = (
        os.path.dirname(node["d2_file"])
        if node.get("source") == "file"
        else builder.srcdir
    )
    cache_dir = _multiboard_cache_dir(builder)
    try:
        cache_key, rendered_files = render.render_multiboard_backend(
            final_script.encode("utf-8"),
            "svg",
            resolved,
            cache_dir,
            binary=getattr(config, "d2_binary", "d2"),
            fonts=getattr(config, "d2_fonts", {}) or {},
            timeout=getattr(config, "d2_timeout", 120),
            cwd=cwd,
        )
    except D2Error as exc:
        if getattr(config, "d2_strict", False):
            raise
        logger.warning("d2 render failed: %s", exc, location=location)
        raise docutils_nodes.SkipNode

    tree = boards.parse_board_tree(raw_script, cwd=cwd)
    ordered_boards, board_files, initial_id = boards.reconcile_rendered_dir(
        tree, rendered_files, "svg"
    )
    if len(ordered_boards) <= 1:
        # Single-board after all (e.g. heuristic matched inside a string).
        return False

    rel_to_board_id = {b.rel_path: b.board_id for b in ordered_boards}
    board_labels = {b.board_id: b.label for b in ordered_boards}
    redirect_blank = getattr(config, "d2_redirect_links_to_blank_page", True)

    board_svgs: Dict[str, str] = {}
    for board in ordered_boards:
        with open(board_files[board.board_id], "r", encoding="utf-8") as fh:
            svg_txt = fh.read()
        svg_txt = interactive.adapt_svg_dark_media(svg_txt)
        svg_txt = interactive.rewrite_board_svg_links(
            svg_txt,
            board.rel_path,
            rel_to_board_id,
            board_labels,
            redirect_external_blank=redirect_blank,
        )
        board_svgs[board.board_id] = svg_txt

    seq = getattr(builder, "_d2_interactive_seq", 0) + 1
    builder._d2_interactive_seq = seq
    viewer_id = "%s-%d" % (cache_key[:10], seq)

    css_class = node_options.get("class") or []
    if isinstance(css_class, str):
        css_class = [css_class]

    widget_html = interactive.render_interactive_html(
        viewer_id,
        ordered_boards,
        board_svgs,
        initial_id,
        root=tree,
        alt=node_options.get("alt", ""),
        width=node_options.get("width"),
        css_class=css_class,
        align=node_options.get("align"),
    )
    self.body.append(widget_html)
    raise docutils_nodes.SkipNode


def html_visit_d2node(self, node: d2node) -> None:
    """Render to svg/png and emit an interactive viewer, ``<object>``, or ``<img>``."""
    builder = self.builder
    fmt = _resolve_builder_format(builder, node)
    pre_rendered = node.get("pre_rendered_file")
    is_epub = str(getattr(builder, "name", "") or "").lower().startswith("epub")

    if not pre_rendered and not is_epub and fmt == "svg":
        if _emit_interactive_html(self, node):
            return

    emit_dual = (
        not pre_rendered
        and not node.get("pre_rendered_dark_file")
        and _should_emit_dual_dark_variants(node, builder)
    )
    out_name = pre_rendered or _render_to_image(
        node, builder, fmt, is_dual_light=emit_dual
    )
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

    if is_epub or fmt != "svg":
        # Apple Books and other EPUB3 readers handle <img> far more reliably than
        # <object type="image/svg+xml">, including dark-mode CSS/class switching.
        self.body.append(
            '<img src="%s" alt="%s"%s />'
            % (self.encode(uri), self.encode(alt), class_attr)
        )
    else:
        # <object> keeps SVG interactivity (links); alt text is the fallback.
        self.body.append(
            '<object type="image/svg+xml" data="%s"%s>%s</object>'
            % (self.encode(uri), class_attr, self.encode(alt))
        )

    if align:
        self.body.append("</div>")

    if emit_dual:
        stem, ext = os.path.splitext(out_name)
        dark_sibling_name = f"{stem}-dark{ext}"
        image_dir = os.path.join(builder.outdir, builder.imagedir)
        dark_sibling_path = os.path.join(image_dir, dark_sibling_name)
        built_dark = getattr(builder, "_doxtr_d2_dark_siblings", None)
        if not isinstance(built_dark, set):
            built_dark = set()
            builder._doxtr_d2_dark_siblings = built_dark
        if dark_sibling_name not in built_dark:
            dark_rendered_name = _render_to_image(node, builder, fmt, force_dark=True)
            if dark_rendered_name and dark_rendered_name != dark_sibling_name:
                src_p = os.path.join(image_dir, dark_rendered_name)
                if os.path.isfile(src_p):
                    os.replace(src_p, dark_sibling_path)
            built_dark.add(dark_sibling_name)
        app = getattr(builder, "_app", None) or getattr(builder, "app", None)
        if os.path.isfile(dark_sibling_path):
            if darkmode.register_native_image_pair is not None and app is not None:
                darkmode.register_native_image_pair(app, out_name, dark_sibling_name)
            env = getattr(builder, "env", None)
            if is_epub and env is not None:
                native_set = getattr(env, "_doxtr_epub_native_dark_siblings", None)
                if not isinstance(native_set, set):
                    native_set = set(native_set or ())
                native_set.add(dark_sibling_name)
                env._doxtr_epub_native_dark_siblings = native_set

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
    fmt = _resolve_builder_format(builder, node)
    pre_rendered = node.get("pre_rendered_file")
    emit_dual = (
        not pre_rendered
        and not node.get("pre_rendered_dark_file")
        and _should_emit_dual_dark_variants(node, builder)
    )
    out_name = pre_rendered or _render_to_image(
        node, builder, fmt, is_dual_light=emit_dual
    )
    if out_name is None:
        raise docutils_nodes.SkipNode

    options = node.get("options", {})
    width = _latex_width(options.get("width"), builder.config)
    align = options.get("align")
    pdf_page = node.get("pdf_page")

    # Image path relative to the LaTeX output dir's image dir.
    rel = os.path.join(builder.imagedir, out_name).replace(os.sep, "/")

    if pdf_page is not None and fmt == "pdf":
        include = (
            r"\sphinxincludegraphics[page=%d,width=%s,height=0.85\textheight,keepaspectratio]{%s}"
            % (int(pdf_page), width, rel)
        )
    else:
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
    options = node.get("options", {}) or {}
    target = options.get("target")
    try:
        raw_script = _read_script(node)
    except OSError:
        raw_script = ""
    if formats.is_multiboard(raw_script) and target in (None, "", "*"):
        cwd = (
            os.path.dirname(node["d2_file"])
            if node.get("source") == "file" and node.get("d2_file")
            else getattr(getattr(self, "builder", None), "srcdir", None)
        )
        tree = boards.parse_board_tree(raw_script, cwd=cwd)
        ordered = boards.bfs_boards(tree, include_root=True)
        bmap = boards.build_board_map(ordered)
        titles = ", ".join(b.breadcrumb_title(bmap) for b in ordered)
        self.add_text("[d2 diagram: %s (boards: %s)]" % (alt or "diagram", titles))
    else:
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
    pre_rendered = node.get("pre_rendered_file")
    try:
        out_name = pre_rendered or _render_to_image(node, builder, "png")
    except D2Error:
        out_name = None
    if out_name is None:
        _placeholder(self, node)
        return
    alt = node.get("options", {}).get("alt", "")
    rel = os.path.join(builder.imagedir, out_name)
    self.body.append("\n@image{%s,,,%s,png}\n" % (rel.rsplit(".", 1)[0], alt))
    raise docutils_nodes.SkipNode
