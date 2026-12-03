"""The ``.. d2::`` reStructuredText directive.

Parses the directive into a :class:`~doxtr_d2.nodes.d2node`, capturing the d2
script (inline content **or** a file argument, mutually exclusive) plus all
rendering options. Actual rendering happens later, in the builder visitors, so
that per-builder format resolution and dark-mode injection can run with full
build context.
"""

from __future__ import annotations

from typing import Any, Dict, List

from docutils import nodes as docutils_nodes
from docutils.parsers.rst import directives
from sphinx.util import logging as sphinx_logging
from sphinx.util.docutils import SphinxDirective

from .nodes import d2node

logger = sphinx_logging.getLogger(__name__)

# mp-convention truthy tokens for boolean options.
_TRUE_TOKENS = frozenset({"", "1", "true", "yes", "on"})
_FALSE_TOKENS = frozenset({"0", "false", "no", "off"})


def _flag_or_bool(argument: Any) -> bool:
    """Parse a boolean directive option (mp convention).

    A bare flag (``:sketch:`` with no value) yields ``None`` from docutils, which
    we treat as ``True``. Explicit ``true/yes/on/1`` -> True; ``false/no/off/0``
    -> False. Anything else raises so the user gets a clear error.
    """
    if argument is None:
        return True
    token = str(argument).strip().lower()
    if token in _TRUE_TOKENS:
        return True
    if token in _FALSE_TOKENS:
        return False
    raise ValueError("expected a boolean (true/false/yes/no/on/off/1/0)")


def _format_choice(argument: str) -> str:
    return directives.choice(argument, ("svg", "png", "pdf", "gif"))


def _align_choice(argument: str) -> str:
    return directives.choice(argument, ("left", "center", "right"))


def _multiboard_choice(argument: str) -> str:
    return directives.choice(
        argument, ("interactive", "animate", "root", "expand", "error")
    )


class D2Directive(SphinxDirective):
    """``.. d2::`` -- render a d2 diagram.

    Usage::

        .. d2::

           a -> b

    or with a file argument (mutually exclusive with inline content)::

        .. d2:: diagrams/arch.d2
    """

    has_content = True
    required_arguments = 0
    optional_arguments = 1
    final_argument_whitespace = False

    option_spec: Dict[str, Any] = {
        "align": _align_choice,
        "alt": directives.unchanged,
        "caption": directives.unchanged,
        "class": directives.class_option,
        "width": directives.length_or_percentage_or_unitless,
        "name": directives.unchanged,
        "theme": directives.nonnegative_int,
        "dark_theme": directives.nonnegative_int,
        "layout": directives.unchanged,
        "pad": directives.positive_int,
        "sketch": _flag_or_bool,
        "scale": float,
        "center": _flag_or_bool,
        "format": _format_choice,
        "target": directives.unchanged,
        "animate_interval": directives.positive_int,
        "multiboard": _multiboard_choice,
    }

    def run(self) -> List[docutils_nodes.Node]:
        """Parse the directive into a :class:`~doxtr_d2.nodes.d2node`.

        Enforces the file-argument XOR inline-content rule (warn + skip if both
        or neither are given), collects the render options, resolves a file
        argument relative to the current document (registering a rebuild
        dependency), and wraps the node in a ``figure`` when a ``:caption:`` is
        present. Actual rendering is deferred to the builder visitors.
        """
        env = self.env
        has_arg = bool(self.arguments)
        has_content = bool("".join(self.content).strip())

        # File-arg XOR inline content.
        if has_arg and has_content:
            logger.warning(
                "d2 directive takes either a file argument or inline content, "
                "not both; skipping",
                location=(env.docname, self.lineno),
            )
            return []
        if not has_arg and not has_content:
            logger.warning(
                "d2 directive requires a file argument or inline content; "
                "skipping",
                location=(env.docname, self.lineno),
            )
            return []

        node = d2node()
        node["docname"] = env.docname
        node["lineno"] = self.lineno
        node["options"] = self._collect_options()

        if has_arg:
            # Resolve the file relative to the current document; register a
            # dependency so edits trigger a rebuild. i18n image search mirrors
            # the mp reference.
            rel_filename, filename = env.relfn2path(self.arguments[0].strip())
            env.note_dependency(rel_filename)
            node["d2_file"] = filename
            node["d2_relfile"] = rel_filename
            node["source"] = "file"
        else:
            node["d2_script"] = "\n".join(self.content)
            node["source"] = "inline"

        # Wrap in a figure when a caption is given (supports inline roles/xrefs).
        caption = self.options.get("caption")
        if caption:
            return [self._build_figure(node, caption)]

        self.add_name(node)
        return [node]

    def _collect_options(self) -> Dict[str, Any]:
        """Collect the render-affecting options into a plain dict.

        Presentation-only options (``caption``, ``name``) are handled in
        ``run`` and excluded here so they do not perturb the render cache key.
        """
        keys = (
            "align",
            "alt",
            "class",
            "width",
            "theme",
            "dark_theme",
            "layout",
            "pad",
            "sketch",
            "scale",
            "center",
            "format",
            "target",
            "animate_interval",
            "multiboard",
        )
        return {k: self.options[k] for k in keys if k in self.options}

    def _build_figure(
        self, node: d2node, caption: str
    ) -> docutils_nodes.figure:
        """Wrap *node* in a figure with a parsed caption (inline markup ok)."""
        figure = docutils_nodes.figure("", node)
        if "align" in self.options:
            figure["align"] = self.options["align"]

        caption_node = docutils_nodes.caption(caption, "")
        self.state.nested_parse(
            _string_to_lines(caption),
            self.content_offset,
            caption_node,
        )
        if caption_node.children and isinstance(
            caption_node.children[0], docutils_nodes.paragraph
        ):
            # Unwrap the paragraph the parser inserts so caption holds inlines.
            caption_node = docutils_nodes.caption(
                caption, "", *caption_node.children[0].children
            )
        figure += caption_node

        self.add_name(figure)
        return figure


def _string_to_lines(text: str):
    """Wrap a string in a docutils ViewList so it can be nested-parsed."""
    from docutils.statemachine import StringList

    return StringList(text.splitlines() or [text], source="<d2-caption>")
