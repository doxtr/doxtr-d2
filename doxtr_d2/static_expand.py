"""Post-transform that expands multi-board D2 diagrams for static builders.

In non-interactive output formats (LaTeX/PDF, EPUB, Confluence, Texinfo, PNG,
or explicit ``:multiboard: expand`` HTML), a single clickable drill-down widget
is not possible, so every view in ``layers`` / ``scenarios`` / ``steps`` would
otherwise be lost behind board 1.

This transform runs at priority 350 (before Confluence's asset transform at 400)
and expands each multi-board ``d2node`` into sequential sibling ``figure``
nodes ordered **level-by-level (breadth-first)**:

- Level 0: Overview (root board, when present)
- Level 1: Direct layers / scenarios / steps
- Level 2+: Nested detail layers / scenarios / steps

For LaTeX PDF, D2 compiles the multipage PDF once and each expanded figure embeds
its mapped 1-based page via ``\\sphinxincludegraphics[page=k,...]``. For SVG/PNG
builders (EPUB, Confluence, Texinfo, raster HTML), D2 compiles the multi-board
directory once into the doctree cache and flattens each board into
``<image_dir>/d2-<hash>-b<idx>.<ext>`` (plus paired ``-dark`` variants for EPUB
``auto`` dark mode).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from docutils import nodes as docutils_nodes
from sphinx.util import logging as sphinx_logging

from . import boards, darkmode, formats, links, render
from .errors import D2Error
from .nodes import (
    _build_final_script,
    _merge_options,
    _multiboard_cache_dir,
    _read_script,
    _render_to_image,
    _resolve_builder_format,
    _should_emit_dual_dark_variants,
    d2node,
)

logger = sphinx_logging.getLogger(__name__)

_EXPANDABLE_BUILDERS = (
    "latex",
    "epub",
    "epub3",
    "confluence",
    "singleconfluence",
    "texinfo",
    "html",
    "dirhtml",
    "singlehtml",
    "readthedocs",
)


def _atomic_copy_file(
    src_path: str,
    dst_path: str,
    *,
    post_process: Optional[Any] = None,
) -> None:
    """Copy *src_path* to *dst_path* atomically, optionally transforming text."""
    dst_dir = os.path.dirname(dst_path)
    os.makedirs(dst_dir, exist_ok=True)
    if post_process is None:
        tmp_fd, tmp_path = tempfile.mkstemp(prefix="d2-copy-", dir=dst_dir)
        os.close(tmp_fd)
        try:
            shutil.copyfile(src_path, tmp_path)
            os.replace(tmp_path, dst_path)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        return

    with open(src_path, "r", encoding="utf-8") as handle:
        text = handle.read()
    transformed = post_process(text)
    tmp_fd, tmp_path = tempfile.mkstemp(prefix="d2-copy-", dir=dst_dir)
    os.close(tmp_fd)
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            handle.write(transformed)
        os.replace(tmp_path, dst_path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _clone_d2node(source: d2node) -> d2node:
    """Create a fresh ``d2node`` preserving source path/script and options."""
    cloned = d2node()
    for key in ("docname", "lineno", "source", "d2_file", "d2_relfile", "d2_script"):
        if key in source:
            cloned[key] = source[key]
    cloned["options"] = dict(source.get("options", {}) or {})
    return cloned


def _build_caption_node(
    base_caption: Optional[docutils_nodes.caption],
    board: boards.BoardNode,
    board_map: Dict[str, boards.BoardNode],
    total_boards: int,
) -> docutils_nodes.caption:
    """Build a docutils ``caption`` for an expanded board figure."""
    board_title = board.breadcrumb_title(board_map)
    if base_caption is None:
        return docutils_nodes.caption(board_title, board_title)

    copied_children = [c.deepcopy() for c in base_caption.children]
    if total_boards > 1:
        suffix = " \u2014 " + board_title
        copied_children.append(docutils_nodes.Text(suffix))
    return docutils_nodes.caption(
        "".join(c.astext() for c in copied_children), "", *copied_children
    )


def _expand_in_doctree(
    document: Any,
    orig_node: d2node,
    entries: List[Tuple[boards.BoardNode, Dict[str, Any]]],
    board_map: Dict[str, boards.BoardNode],
) -> None:
    """Replace *orig_node* (or its wrapping ``figure``) with BFS figures."""
    if not entries:
        return

    parent = orig_node.parent
    is_wrapped_figure = (
        isinstance(parent, docutils_nodes.figure)
        and sum(1 for c in parent.children if isinstance(c, d2node)) == 1
    )

    if len(entries) == 1:
        _board, meta = entries[0]
        for k, v in meta.items():
            orig_node[k] = v
        return

    outer_caption: Optional[docutils_nodes.caption] = None
    align = (orig_node.get("options", {}) or {}).get("align")
    if is_wrapped_figure:
        outer_caption = next(
            (c for c in parent.children if isinstance(c, docutils_nodes.caption)),
            None,
        )
        if parent.get("align"):
            align = parent["align"]

    total = len(entries)
    new_figures: List[docutils_nodes.figure] = []
    for idx, (board, meta) in enumerate(entries):
        node_copy = _clone_d2node(orig_node)
        for k, v in meta.items():
            node_copy[k] = v
        caption_node = _build_caption_node(outer_caption, board, board_map, total)
        if idx == 0 and is_wrapped_figure:
            # Reuse the original figure object so existing document.ids /
            # nameids cross-reference anchors remain valid in-place.
            parent.clear()
            parent += node_copy
            parent += caption_node
            fig = parent
        else:
            fig = docutils_nodes.figure("", node_copy, caption_node)
            if align:
                fig["align"] = align
            if idx == 0 and not is_wrapped_figure:
                # Preserve :name: ids from an uncaptioned d2node on fig 0.
                for key in ("ids", "names", "classes"):
                    vals = list(orig_node.get(key, []) or [])
                    if vals:
                        fig[key] = vals
                if hasattr(document, "ids"):
                    for fid in fig.get("ids", []):
                        document.ids[fid] = fig
            if not fig.get("ids") and hasattr(document, "set_id"):
                document.set_id(fig)
        new_figures.append(fig)

    if is_wrapped_figure:
        grandparent = parent.parent
        pos = grandparent.index(parent)
        for offset, extra_fig in enumerate(new_figures[1:], start=1):
            grandparent.insert(pos + offset, extra_fig)
    else:
        orig_node.replace_self(new_figures)


def _remove_node(node: d2node) -> None:
    """Safely remove a failed ``d2node`` (or its wrapping empty ``figure``)."""
    parent = node.parent
    if parent is None:
        return
    if (
        isinstance(parent, docutils_nodes.figure)
        and parent.parent is not None
        and sum(1 for c in parent.children if isinstance(c, d2node)) == 1
    ):
        parent.parent.remove(parent)
    else:
        parent.remove(node)


def _expand_node(node: d2node, builder: Any, document: Any) -> None:
    """Check whether *node* requires static BFS expansion and apply it."""
    if node.get("pre_rendered_file"):
        return

    config = builder.config
    fmt = _resolve_builder_format(builder, node)
    raw_script = _read_script(node)
    merged_opts = _merge_options(node, config)
    mode = formats.resolve_multiboard_mode(
        raw_script, fmt, merged_opts, config, builder_name=builder.name
    )
    if mode != "expand":
        return

    location = (node.get("docname"), node.get("lineno"))
    cwd = (
        os.path.dirname(node["d2_file"])
        if node.get("source") == "file"
        else builder.srcdir
    )
    image_dir = os.path.join(builder.outdir, builder.imagedir)
    board_tree = boards.parse_board_tree(raw_script, cwd=cwd)

    if fmt == "pdf":
        out_name = _render_to_image(node, builder, "pdf")
        if out_name is None:
            _remove_node(node)
            return
        pdf_path = os.path.join(image_dir, out_name)
        mapped = boards.map_pdf_pages_bfs(board_tree, pdf_path)
        board_map = boards.build_board_map([b for b, _ in mapped])
        entries = [
            (board, {"pre_rendered_file": out_name, "pdf_page": page_num})
            for board, page_num in mapped
        ]
        _expand_in_doctree(document, node, entries, board_map)
        return

    # SVG / PNG static expansion (EPUB, Confluence, Texinfo, PNG-HTML, expand HTML).
    directive_format = (node.get("options", {}) or {}).get("format")
    if directive_format:
        fmt_error = formats.validate_directive_format(directive_format, builder.name)
        if fmt_error:
            if getattr(config, "d2_strict", False):
                raise D2Error(fmt_error)
            logger.warning("%s; falling back to %r", fmt_error, fmt, location=location)

    stdin_bytes, resolved = _build_final_script(node, builder, fmt)
    layout_error = formats.validate_layout(resolved.get("layout"), config)
    if layout_error:
        if getattr(config, "d2_strict", False):
            raise D2Error(layout_error)
        logger.warning(
            "%s; falling back to the default layout", layout_error, location=location
        )
        resolved.pop("layout", None)

    cache_dir = _multiboard_cache_dir(builder)
    transparent = darkmode.is_transparent_enabled(config)
    try:
        cache_key, rendered_files = render.render_multiboard_backend(
            stdin_bytes,
            fmt,
            resolved,
            cache_dir,
            binary=getattr(config, "d2_binary", "d2"),
            fonts=getattr(config, "d2_fonts", {}) or {},
            timeout=getattr(config, "d2_timeout", 120),
            cwd=cwd,
            transparent=transparent,
        )
    except D2Error as exc:
        if getattr(config, "d2_strict", False):
            raise
        logger.warning("d2 render failed: %s", exc, location=location)
        _remove_node(node)
        return

    ordered_boards, board_files, _ = boards.reconcile_rendered_dir(
        board_tree, rendered_files, fmt
    )
    if not ordered_boards:
        return

    # Check whether HTML or EPUB auto dark mode needs paired native -dark.<fmt> files.
    dark_board_files: Dict[str, str] = {}
    is_epub = str(getattr(builder, "name", "") or "").lower().startswith("epub")
    emit_dual = _should_emit_dual_dark_variants(node, builder)
    if emit_dual:
        try:
            dark_bytes, dark_resolved = _build_final_script(
                node, builder, fmt, force_dark=True
            )
            dark_resolved.pop("layout", None) if layout_error else None
            _, dark_rendered = render.render_multiboard_backend(
                dark_bytes,
                fmt,
                dark_resolved,
                cache_dir,
                binary=getattr(config, "d2_binary", "d2"),
                fonts=getattr(config, "d2_fonts", {}) or {},
                timeout=getattr(config, "d2_timeout", 120),
                cwd=cwd,
                transparent=transparent,
            )
            dark_tree = boards.parse_board_tree(raw_script, cwd=cwd)
            _, dark_board_files, _ = boards.reconcile_rendered_dir(
                dark_tree, dark_rendered, fmt
            )
        except D2Error as exc:
            logger.warning("d2 dark render failed: %s", exc, location=location)
            dark_board_files = {}

    post_proc = None
    if (
        not is_epub
        and fmt == "svg"
        and getattr(config, "d2_redirect_links_to_blank_page", True)
    ):
        post_proc = links.redirect_links_to_blank_page

    app = getattr(builder, "_app", None) or getattr(builder, "app", None)
    os.makedirs(image_dir, exist_ok=True)
    board_map = boards.build_board_map(ordered_boards)
    entries: List[Tuple[boards.BoardNode, Dict[str, Any]]] = []

    for idx, board in enumerate(ordered_boards):
        src_path = board_files[board.board_id]
        flat_name = "d2-%s-b%d.%s" % (cache_key, idx, fmt)
        dst_path = os.path.join(image_dir, flat_name)
        _atomic_copy_file(src_path, dst_path, post_process=post_proc)
        darkmode.mark_rendered_image_dark_ready(
            app, flat_name, native_handled=not emit_dual
        )

        meta: Dict[str, Any] = {
            "pre_rendered_file": flat_name,
            "_d2_format_validated": True,
        }
        if board.board_id in dark_board_files:
            dark_flat = "d2-%s-b%d-dark.%s" % (cache_key, idx, fmt)
            dark_dst = os.path.join(image_dir, dark_flat)
            _atomic_copy_file(dark_board_files[board.board_id], dark_dst)
            darkmode.mark_rendered_image_dark_ready(app, dark_flat, force=True)
            if darkmode.register_native_image_pair is not None and app is not None:
                darkmode.register_native_image_pair(app, flat_name, dark_flat)
            env = getattr(builder, "env", None)
            if is_epub and env is not None:
                native_set = getattr(env, "_doxtr_epub_native_dark_siblings", None)
                if not isinstance(native_set, set):
                    native_set = set(native_set or ())
                native_set.add(dark_flat)
                env._doxtr_epub_native_dark_siblings = native_set
            meta["pre_rendered_dark_file"] = dark_flat

        entries.append((board, meta))

    _expand_in_doctree(document, node, entries, board_map)


def register(app: Any) -> None:
    """Register :class:`MultiBoardStaticExpandTransform` on *app*."""
    try:
        from sphinx.transforms.post_transforms import SphinxPostTransform
    except Exception:  # pragma: no cover - defensive
        return

    class _MultiBoardStaticExpandTransform(SphinxPostTransform):
        builders = _EXPANDABLE_BUILDERS
        # Run before Confluence's asset transform (priority 400).
        default_priority = 350

        def run(self, **kwargs: Any) -> None:
            app_obj = getattr(self.env, "_app", None) or self.app
            builder = app_obj.builder
            for node in list(self.document.findall(d2node)):
                _expand_node(node, builder, self.document)

    app.add_post_transform(_MultiBoardStaticExpandTransform)
