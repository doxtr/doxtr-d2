"""Unit tests for :mod:`doxtr_d2.interactive` (SVG CSS/link rewrite + widget HTML)."""

from __future__ import annotations

import json
import re

from doxtr_d2 import boards, interactive


def test_adapt_svg_dark_media_supports_manual_and_auto():
    svg = (
        '<svg><style type="text/css"><![CDATA['
        ".d2-123 .fill-N1{fill:#0A0F25;}"
        "@media screen and (prefers-color-scheme:dark){"
        ".d2-123 .fill-N1{fill:#CDD6F4;}"
        ".appendix text.text{fill:#CDD6F4}"
        ".light-code{display: none}.dark-code{display: block}"
        "}"
        "]]></style></svg>"
    )
    out = interactive.adapt_svg_dark_media(svg)
    assert 'html[data-color-scheme="dark"] .doxtr-d2-stage .d2-123 .fill-N1{fill:#CDD6F4;}' in out
    assert 'html:not([data-color-scheme="light"]) .doxtr-d2-stage .d2-123 .fill-N1{fill:#CDD6F4;}' in out
    assert 'html[data-color-scheme="dark"] .doxtr-d2-stage .appendix text.text{fill:#CDD6F4}' in out
    assert "prefers-color-scheme: dark" in out


def test_rewrite_board_svg_links_separates_board_and_external():
    svg = (
        '<svg>'
        '<a href="doxtr_shop/index.svg" xlink:href="doxtr_shop/index.svg"><rect/></a>'
        '<a href="https://example.com" xlink:href="https://example.com"><rect/></a>'
        '<a href="other.html#sec"><rect/></a>'
        "</svg>"
    )
    rel_to_id = {
        "index.svg": "index",
        "doxtr_shop/index.svg": "doxtr_shop/index",
    }
    out = interactive.rewrite_board_svg_links(
        svg,
        "index.svg",
        rel_to_id,
        {"index": "Overview", "doxtr_shop/index": "doxtr shop"},
        redirect_external_blank=True,
    )
    # Board link rewritten in-place, never target="_blank".
    assert 'data-d2-board="doxtr_shop/index"' in out
    assert 'class="doxtr-d2-board-link"' in out
    assert "xlink:href=\"doxtr_shop/index.svg\"" not in out

    # External and Sphinx page links keep target="_blank".
    ext_match = re.search(r'<a[^>]*https://example\.com[^>]*>', out)
    assert ext_match and 'target="_blank"' in ext_match.group(0)
    ref_match = re.search(r'<a[^>]*other\.html#sec[^>]*>', out)
    assert ref_match and 'target="_blank"' in ref_match.group(0)


def test_rewrite_board_svg_links_parent_relative_navigation():
    svg = '<svg><a href="../index.svg" xlink:href="../index.svg"><rect/></a></svg>'
    rel_to_id = {"index.svg": "index", "doxtr_shop/index.svg": "doxtr_shop/index"}
    out = interactive.rewrite_board_svg_links(
        svg,
        "doxtr_shop/index.svg",
        rel_to_id,
        {"index": "Overview"},
    )
    assert 'data-d2-board="index"' in out
    assert 'target="_blank"' not in out


def test_render_interactive_html_escapes_script_and_builds_manifest():
    script = '''
    a -> b
    layers: { shop: { x -> y } }
    scenarios: { fail: { a.style.fill: red } }
    steps: { 1: { a -> b: one } }
    '''
    tree = boards.parse_board_tree(script)
    ordered = boards.bfs_boards(tree)
    svgs = {b.board_id: "<svg>board-%s</svg>" % b.board_id for b in ordered}
    html_out = interactive.render_interactive_html(
        "v1",
        ordered,
        svgs,
        "index",
        root=tree,
        alt='Shop </script><img onerror=alert(1)>',
        width="80%",
        css_class=["custom-cls"],
        align="center",
    )
    assert 'id="doxtr-d2-v1"' in html_out
    assert 'style="width: 80%;"' in html_out
    assert "align-center" in html_out
    assert "custom-cls" in html_out
    assert "no-auto-image-adapt" in html_out
    assert "<img onerror" not in html_out

    m = re.search(
        r'<script type="application/json" class="doxtr-d2-manifest">(.*?)</script>',
        html_out,
        re.DOTALL,
    )
    assert m is not None
    data = json.loads(m.group(1).replace(r"<\/", "</"))
    assert data["initial"] == "index"
    assert data["boards"]["index"]["layers"] == ["layers/shop"]
    assert data["boards"]["index"]["scenarios"] == ["scenarios/fail"]
    assert data["boards"]["index"]["steps"] == ["steps/1"]
    assert data["boards"]["scenarios/fail"]["base_id"] == "index"
    assert data["boards"]["steps/1"]["base_id"] == "index"
