"""Interactive HTML/SVG multi-board viewer assembly and SVG post-processing.

Builds a self-contained HTML widget from a directory of SVGs produced by ``d2``:

- Rewrites board-to-board links (``doxtr_shop.svg``, ``../index.svg``) into
  in-place drill-down attributes (``data-d2-board``) while preserving external
  URLs (with ``target="_blank"`` when enabled) and Sphinx ``:ref:``/``:doc:``
  cross-references.
- Adapts ``d2``'s ``@media screen and (prefers-color-scheme:dark)`` CSS rules so
  theme toggles in ``doxtr-html-layout-core`` (``html[data-color-scheme="dark"]``
  / ``"light"``) and OS auto mode both switch diagram colors cleanly without
  resetting the currently active board.
- Emits an accessible toolbar (Back, Up, Breadcrumbs, plus dynamic Layers /
  Scenarios / Steps controls) backed by a compact JSON manifest.
"""

from __future__ import annotations

import html
import json
import posixpath
import re
import urllib.parse
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import links
from .boards import BoardNode, build_board_map

_A_TAG_RE = re.compile(r"<a\b[^>]*>", re.IGNORECASE | re.DOTALL)
_HREF_ATTR_RE = re.compile(
    r"""(?<![:\w-])href\s*=\s*(?P<q>["'])(?P<val>[^"']*)(?P=q)""",
    re.IGNORECASE,
)
_XLINK_HREF_ATTR_RE = re.compile(
    r"""xlink:href\s*=\s*(?P<q>["'])(?P<val>[^"']*)(?P=q)""",
    re.IGNORECASE,
)
_TARGET_ATTR_RE = re.compile(r"""\btarget\s*=\s*["'][^"']*["']""", re.IGNORECASE)
_CLASS_ATTR_RE = re.compile(
    r"""\bclass\s*=\s*(?P<q>["'])(?P<val>[^"']*)(?P=q)""",
    re.IGNORECASE,
)
_MEDIA_DARK_HEADER_RE = re.compile(
    r"@media\s+screen\s+and\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)\s*\{",
    re.IGNORECASE,
)


def _prefix_selector_list(selectors: str, prefix: str) -> str:
    parts = [p.strip() for p in selectors.split(",") if p.strip()]
    return ", ".join("%s %s" % (prefix, part) for part in parts)


def _rewrite_css_rules_with_prefix(rules_text: str, prefix: str) -> str:
    """Prefix every selector in flat ``sel{body}`` CSS rules with *prefix*."""
    out: List[str] = []
    n = len(rules_text)
    i = 0
    while i < n:
        brace_open = rules_text.find("{", i)
        if brace_open == -1:
            out.append(rules_text[i:])
            break
        selector = rules_text[i:brace_open].strip()
        # Walk balanced braces for rule body.
        depth = 1
        j = brace_open + 1
        while j < n and depth > 0:
            if rules_text[j] == "{":
                depth += 1
            elif rules_text[j] == "}":
                depth -= 1
            j += 1
        body = rules_text[brace_open:j]
        if selector:
            out.append("%s%s" % (_prefix_selector_list(selector, prefix), body))
        else:
            out.append(body)
        i = j
    return "".join(out)


def adapt_svg_dark_media(svg_text: str) -> str:
    """Adapt D2 ``prefers-color-scheme:dark`` rules for manual + OS toggles.

    Replaces ``@media screen and (prefers-color-scheme:dark){...}`` with:

    1. ``html[data-color-scheme="dark"] .doxtr-d2-stage <sel>{...}`` so manual
       dark toggles work regardless of OS setting.
    2. ``@media screen and (prefers-color-scheme:dark){
       html:not([data-color-scheme="light"]) .doxtr-d2-stage <sel>{...}}`` so
       OS dark mode applies in auto mode while respecting explicit light mode.
    """
    out: List[str] = []
    pos = 0
    n = len(svg_text)

    while pos < n:
        match = _MEDIA_DARK_HEADER_RE.search(svg_text, pos)
        if not match:
            out.append(svg_text[pos:])
            break

        out.append(svg_text[pos : match.start()])
        body_start = match.end()
        depth = 1
        cursor = body_start
        while cursor < n and depth > 0:
            ch = svg_text[cursor]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            cursor += 1

        if depth != 0:
            # Unclosed brace; emit rest untouched.
            out.append(svg_text[match.start() :])
            break

        inner_rules = svg_text[body_start : cursor - 1]
        manual_rules = _rewrite_css_rules_with_prefix(
            inner_rules, 'html[data-color-scheme="dark"] .doxtr-d2-stage'
        )
        auto_rules = _rewrite_css_rules_with_prefix(
            inner_rules, 'html:not([data-color-scheme="light"]) .doxtr-d2-stage'
        )
        out.append(
            "%s@media screen and (prefers-color-scheme: dark){%s}"
            % (manual_rules, auto_rules)
        )
        pos = cursor

    return "".join(out)


def _resolve_board_href(
    href: str,
    current_rel_path: str,
    rel_to_board_id: Mapping[str, str],
) -> Optional[str]:
    """Resolve an SVG ``href`` against *rel_to_board_id*, or ``None``."""
    raw = href.strip()
    if not raw or raw.startswith("#") or links.is_external_uri(raw):
        return None
    # Strip query/fragment if any.
    base_href = raw.split("?", 1)[0].split("#", 1)[0]
    current_dir = posixpath.dirname(current_rel_path)

    for cand_href in (base_href, urllib.parse.unquote(base_href)):
        joined = posixpath.join(current_dir, cand_href) if current_dir else cand_href
        norm = posixpath.normpath(joined).lstrip("./")
        if norm in rel_to_board_id:
            return rel_to_board_id[norm]
        if (norm + ".svg") in rel_to_board_id:
            return rel_to_board_id[norm + ".svg"]
        if (norm + "/index.svg") in rel_to_board_id:
            return rel_to_board_id[norm + "/index.svg"]
    return None


def rewrite_board_svg_links(
    svg_text: str,
    current_rel_path: str,
    rel_to_board_id: Mapping[str, str],
    board_labels: Optional[Mapping[str, str]] = None,
    *,
    redirect_external_blank: bool = True,
) -> str:
    """Rewrite ``<a>`` tags inside an SVG board for in-place drill-down."""
    labels = board_labels or {}

    def _rewrite_tag(match: "re.Match[str]") -> str:
        tag = match.group(0)
        href_m = _HREF_ATTR_RE.search(tag) or _XLINK_HREF_ATTR_RE.search(tag)
        if not href_m:
            return tag
        href = href_m.group("val")
        target_board_id = _resolve_board_href(href, current_rel_path, rel_to_board_id)

        if target_board_id is not None:
            safe_id = html.escape(target_board_id, quote=True)
            board_label = labels.get(target_board_id, target_board_id)
            safe_aria = html.escape("Open board: %s" % board_label, quote=True)
            # Remove old href, xlink:href, target attributes so we replace cleanly.
            cleaned = _HREF_ATTR_RE.sub("", tag)
            cleaned = _XLINK_HREF_ATTR_RE.sub("", cleaned)
            cleaned = _TARGET_ATTR_RE.sub("", cleaned)
            # Append class if already present, else add class attr.
            cls_m = _CLASS_ATTR_RE.search(cleaned)
            if cls_m:
                existing = cls_m.group("val")
                if "doxtr-d2-board-link" not in existing.split():
                    cleaned = _CLASS_ATTR_RE.sub(
                        'class="%s doxtr-d2-board-link"' % html.escape(existing, quote=True),
                        cleaned,
                        count=1,
                    )
                extra_cls = ""
            else:
                extra_cls = ' class="doxtr-d2-board-link"'
            cleaned = re.sub(r"\s+", " ", cleaned[:-1]).strip()
            return (
                '%s href="#d2-board-%s" data-d2-board="%s"%s aria-label="%s">'
                % (cleaned, safe_id, safe_id, extra_cls, safe_aria)
            )

        # External or Sphinx xref link: preserve href, optionally add target="_blank".
        if redirect_external_blank and "target=" not in tag:
            if links.is_external_uri(href):
                return tag[:-1] + ' target="_blank" rel="noopener noreferrer">'
            return tag[:-1] + ' target="_blank">'
        return tag

    return _A_TAG_RE.sub(_rewrite_tag, svg_text)


def build_manifest(
    boards: List[BoardNode],
    initial_board_id: str,
    root: Optional[BoardNode] = None,
) -> Dict[str, Any]:
    """Build the JSON navigation manifest consumed by ``doxtr-d2-interactive.js``."""
    board_map = build_board_map(boards)
    root_present = "index" in board_map
    entries: Dict[str, Any] = {}

    for node in boards:
        ancestors = [
            {
                "id": aid,
                "label": board_map[aid].label,
                "kind": board_map[aid].kind,
            }
            for aid in node.ancestor_ids(board_map)
            if aid in board_map
        ]

        # If root is absent (e.g. `layers: { a: ... b: ... }`), attach top-level
        # sibling boards to a virtual base context so tabs remain navigable.
        base_id: Optional[str] = None
        if node.kind in ("scenario", "step"):
            base_id = node.parent_id if (node.parent_id and node.parent_id in board_map) else None
        elif not root_present and node.parent_id == "index" and root is not None:
            base_id = "__virtual_root__"

        entries[node.board_id] = {
            "id": node.board_id,
            "key": node.key,
            "kind": node.kind,
            "label": node.label,
            "parent_id": node.parent_id if (node.parent_id and node.parent_id in board_map) else None,
            "base_id": base_id,
            "ancestors": ancestors,
            "layers": [c.board_id for c in node.layers if c.board_id in board_map],
            "scenarios": [c.board_id for c in node.scenarios if c.board_id in board_map],
            "steps": [c.board_id for c in node.steps if c.board_id in board_map],
        }

    if not root_present and root is not None:
        entries["__virtual_root__"] = {
            "id": "__virtual_root__",
            "key": "",
            "kind": "root",
            "label": "Overview",
            "parent_id": None,
            "base_id": None,
            "ancestors": [],
            "layers": [c.board_id for c in root.layers if c.board_id in board_map],
            "scenarios": [c.board_id for c in root.scenarios if c.board_id in board_map],
            "steps": [c.board_id for c in root.steps if c.board_id in board_map],
        }

    return {
        "initial": initial_board_id,
        "root_present": root_present,
        "boards": entries,
    }


def render_interactive_html(
    viewer_id: str,
    boards: List[BoardNode],
    board_svgs: Mapping[str, str],
    initial_board_id: str,
    *,
    root: Optional[BoardNode] = None,
    alt: str = "",
    width: Optional[str] = None,
    css_class: Sequence[str] = (),
    align: Optional[str] = None,
) -> str:
    """Render the complete interactive multi-board HTML/SVG container."""
    classes = ["doxtr-d2-viewer", "no-auto-image-adapt"]
    for cls in css_class:
        c = str(cls).strip()
        if c and c not in classes:
            classes.append(c)
    if align in ("left", "center", "right"):
        classes.append("align-%s" % align)

    safe_viewer_id = html.escape("doxtr-d2-%s" % viewer_id, quote=True)
    safe_classes = html.escape(" ".join(classes), quote=True)
    safe_initial = html.escape(initial_board_id, quote=True)
    safe_aria = html.escape(alt or "Interactive D2 diagram", quote=True)

    style_attr = ""
    if width:
        safe_width = html.escape(str(width).strip(), quote=True)
        style_attr = ' style="width: %s;"' % safe_width

    manifest = build_manifest(boards, initial_board_id, root=root)
    # Prevent </script> injection inside inline JSON payload.
    manifest_json = json.dumps(manifest, separators=(",", ":")).replace(
        "</", r"<\/"
    )

    board_divs: List[str] = []
    for node in boards:
        svg_markup = board_svgs.get(node.board_id, "")
        safe_bid = html.escape(node.board_id, quote=True)
        safe_bkind = html.escape(node.kind, quote=True)
        safe_blabel = html.escape(node.label, quote=True)
        hidden_attr = "" if node.board_id == initial_board_id else " hidden"
        board_divs.append(
            '<div class="doxtr-d2-board" data-board-id="%s" data-board-kind="%s" '
            'data-board-label="%s"%s>%s</div>'
            % (safe_bid, safe_bkind, safe_blabel, hidden_attr, svg_markup)
        )

    return (
        '<div class="{classes}" id="{vid}" data-doxtr-d2-viewer="true" '
        'data-initial-board="{initial}"{style} role="region" aria-label="{aria}" '
        'tabindex="0">\n'
        '  <div class="doxtr-d2-toolbar">\n'
        '    <div class="doxtr-d2-nav">\n'
        '      <button type="button" class="doxtr-d2-btn doxtr-d2-back" '
        'data-d2-action="back" disabled aria-label="Go back">&#8592; Back</button>\n'
        '      <button type="button" class="doxtr-d2-btn doxtr-d2-up" '
        'data-d2-action="up" hidden aria-label="Go up one level">&#8593; Up</button>\n'
        '      <nav class="doxtr-d2-breadcrumbs" aria-label="Diagram layers"></nav>\n'
        '    </div>\n'
        '    <div class="doxtr-d2-controls"></div>\n'
        '  </div>\n'
        '  <div class="doxtr-d2-stage">\n'
        '    {boards}\n'
        '  </div>\n'
        '  <script type="application/json" class="doxtr-d2-manifest">{manifest}</script>\n'
        '</div>'
    ).format(
        classes=safe_classes,
        vid=safe_viewer_id,
        initial=safe_initial,
        style=style_attr,
        aria=safe_aria,
        boards="\n    ".join(board_divs),
        manifest=manifest_json,
    )
