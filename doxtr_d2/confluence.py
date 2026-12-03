"""Confluence builder support for d2 diagrams.

The core extension renders d2 diagrams by emitting a custom :class:`d2node`
and registering per-builder *translator visitors* (``nodes.py``) for the html,
latex, text, man and texinfo builders. ``sphinxcontrib-confluencebuilder`` has
no visitor for ``d2node``, so without this module every d2 diagram is silently
dropped from a ``make confluence`` build -- even though ``formats.py`` already
declares ``confluence -> png`` in :data:`DEFAULT_BUILDER_FORMATS`.

A translator visitor alone is *not* sufficient for Confluence. The Confluence
builder uploads images as page attachments, and it discovers those attachments
by scanning each resolved doctree for docutils ``image`` nodes *before*
translation (``ConfluenceBuilder.assemble_doctree`` ->
``ConfluenceAssetManager.preprocess_doctree``). A ``d2node`` is never an
``image``, so an image referenced only at write time would never be uploaded
and the diagram would render as a broken attachment reference.

Fix: a :class:`~sphinx.transforms.post_transforms.SphinxPostTransform`
(restricted to the confluence builders) that runs during the resolve phase --
early enough that its result is persisted into the doctree the asset manager
later reads. It renders each ``d2node`` to a raster image under the builder
image dir and replaces the node with a real ``image`` node. The Confluence
builder then collects, uploads and references the attachment, and the existing
figure/caption wrapper is rendered by the builder's native handlers.

This module is self-contained and import-guarded: if Sphinx's post-transform
base class is unavailable the registration is a no-op, so the core extension
keeps working for every other builder.
"""

from __future__ import annotations

import os
from typing import Any

from docutils import nodes as docutils_nodes
from sphinx.util import logging as sphinx_logging

from . import formats
from .nodes import _render_to_image, d2node

logger = sphinx_logging.getLogger(__name__)

# Confluence's storage format embeds raster/vector attachments; a flat raster
# is the most portable, so fall back to png when the resolved format is not an
# image Confluence can attach (pdf/gif are page-embed formats for other
# builders). svg is kept when explicitly resolved, since Confluence can attach
# and render svg.
_CONFLUENCE_EMBEDDABLE = frozenset({"png", "svg"})


class ConfluenceD2PostTransform:
    """Replace every ``d2node`` with a rendered ``image`` node (Confluence).

    Registered only for the ``confluence``/``singleconfluence`` builders via
    :func:`register`. The class body is assembled lazily in :func:`register`
    so importing this module never hard-depends on Sphinx internals.
    """


def register(app: Any) -> None:
    """Register the Confluence d2 post-transform on *app*.

    Safe to call unconditionally from the extension ``setup``; it is a no-op if
    Sphinx's ``SphinxPostTransform`` base class cannot be imported.
    """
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
                _convert_node(node, builder)

    app.add_post_transform(_ConfluenceD2PostTransform)


def _convert_node(node: d2node, builder: Any) -> None:
    """Render *node* to an image and replace it with an ``image`` node."""
    fmt = formats.resolve_format(
        builder.name, node.get("options", {}), builder.config
    )
    if fmt not in _CONFLUENCE_EMBEDDABLE:
        # pdf/gif are not Confluence-embeddable attachments; fall back to png.
        fmt = "png"

    out_name = node.get("pre_rendered_file") or _render_to_image(node, builder, fmt)
    if out_name is None:
        # Render failed (already warned by _render_to_image). Drop the node so
        # the Confluence translator does not choke on an unknown d2node.
        node.parent.remove(node)
        return

    options = node.get("options", {}) or {}
    # uri is relative to the build output dir. The Confluence asset manager's
    # find_env_abspath() checks the source dir first and then falls back to the
    # output dir, which is where _render_to_image writes the file.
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
