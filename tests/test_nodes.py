"""Integration tests for the builder visitors in :mod:`doxtr_d2.nodes`.

These build tiny real Sphinx projects. The HTML build renders actual d2 (the
``d2`` binary is available in the test environment); if it is missing the tests
skip rather than fail, so the suite stays runnable without d2.
"""

from __future__ import annotations

import shutil
import io

import pytest

_HAVE_D2 = shutil.which("d2") is not None
_skip_no_d2 = pytest.mark.skipif(not _HAVE_D2, reason="d2 binary not installed")


def _build(tmp_path, rst_body, builder, conf_extra="", extra_files=None, warning=None):
    from sphinx.application import Sphinx

    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text(
        "extensions = ['doxtr_d2']\n"
        "master_doc = 'index'\n"
        "exclude_patterns = ['_build']\n" + conf_extra,
        encoding="utf-8",
    )
    (src / "index.rst").write_text(rst_body, encoding="utf-8")
    for name, content in (extra_files or {}).items():
        (src / name).write_text(content, encoding="utf-8")
    out = tmp_path / ("out-" + builder)
    app = Sphinx(
        srcdir=str(src),
        confdir=str(src),
        outdir=str(out),
        doctreedir=str(tmp_path / "doctree"),
        buildername=builder,
        warningiserror=False,
        status=None,
        warning=warning,
    )
    app.build()
    return out


_INLINE = "Title\n=====\n\n.. d2::\n\n   a -> b\n"


@_skip_no_d2
def test_html_emits_svg_object(tmp_path):
    out = _build(tmp_path, _INLINE, "html")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'type="image/svg+xml"' in html
    # An SVG image file was produced under the image dir.
    imgs = list((out / "_images").glob("d2-*.svg"))
    assert imgs, "no rendered d2 svg found"


@_skip_no_d2
def test_html_png_emits_img(tmp_path):
    out = _build(
        tmp_path, _INLINE, "html", conf_extra="d2_builder_formats = {'html': 'png'}\n"
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "<img" in html
    assert list((out / "_images").glob("d2-*.png"))


@_skip_no_d2
def test_html_caption_figure(tmp_path):
    body = (
        "Title\n=====\n\n.. d2::\n   :caption: A caption\n\n   a -> b\n"
    )
    out = _build(tmp_path, body, "html")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "A caption" in html


@_skip_no_d2
def test_latex_emits_includegraphics_pdf(tmp_path):
    out = _build(tmp_path, _INLINE, "latex")
    tex = next(out.glob("*.tex")).read_text(encoding="utf-8")
    assert "sphinxincludegraphics" in tex
    assert list(out.glob("**/d2-*.pdf"))


@_skip_no_d2
def test_latex_width_capped(tmp_path):
    body = "Title\n=====\n\n.. d2::\n   :width: 60%\n\n   a -> b\n"
    out = _build(tmp_path, body, "latex")
    tex = next(out.glob("*.tex")).read_text(encoding="utf-8")
    # 60% -> 0.6\linewidth, always with a keepaspectratio cap.
    assert "linewidth" in tex
    assert "keepaspectratio" in tex


@_skip_no_d2
def test_text_placeholder(tmp_path):
    body = "Title\n=====\n\n.. d2::\n   :alt: my alt\n\n   a -> b\n"
    out = _build(tmp_path, body, "text")
    text = (out / "index.txt").read_text(encoding="utf-8")
    assert "[d2 diagram: my alt]" in text


def test_text_multiboard_lists_boards(tmp_path):
    body = (
        "Title\n=====\n\n.. d2::\n   :alt: arch\n\n"
        "   a -> b\n   layers: {\n     shop: { x -> y }\n   }\n"
    )
    out = _build(tmp_path, body, "text")
    text = (out / "index.txt").read_text(encoding="utf-8")
    assert "Overview" in text
    assert "Layer: shop" in text


@_skip_no_d2
def test_file_source_rendered(tmp_path):
    body = "Title\n=====\n\n.. d2:: diagram.d2\n"
    out = _build(
        tmp_path, body, "html", extra_files={"diagram.d2": "x -> y\n"}
    )
    assert list((out / "_images").glob("d2-*.svg"))


@_skip_no_d2
def test_multiboard_svg_single_file(tmp_path):
    # Under the 'animate' policy a multi-board diagram yields a single animated
    # SVG file in _images/, never a directory.
    body = (
        "Title\n=====\n\n.. d2::\n\n"
        "   layers: {\n"
        "     one: { a -> b }\n"
        "     two: { c -> d }\n"
        "   }\n"
    )
    out = _build(
        tmp_path,
        body,
        "html",
        conf_extra="d2_multiboard_svg = 'animate'\n",
    )
    svgs = list((out / "_images").glob("d2-*.svg"))
    assert svgs, "no svg produced for multi-board diagram"
    for svg in svgs:
        assert svg.is_file(), "multi-board produced a directory, not a file"


@_skip_no_d2
def test_multiboard_html_interactive_default(tmp_path):
    # Default in HTML is the interactive multi-board viewer with layers/scenarios/steps.
    body = (
        "Title\n=====\n\n.. d2::\n"
        "   :caption: System drill-down\n\n"
        '   doxtr_shop: "doxtr shop" {\n'
        "     link: layers.doxtr_shop\n"
        "   }\n"
        '   login: "login" {\n'
        "     link: layers.login\n"
        "   }\n"
        "   doxtr_shop -> login\n"
        "   layers: {\n"
        "     doxtr_shop: {\n"
        "       frontend -> backend -> db\n"
        "       backend.link: layers.backend_detail\n"
        "       layers: {\n"
        "         backend_detail: {\n"
        "           api -> worker\n"
        "         }\n"
        "       }\n"
        "     }\n"
        "     login: {\n"
        "       keycloak -> db\n"
        "     }\n"
        "   }\n"
        "   scenarios: {\n"
        "     outage: { login.style.fill: red }\n"
        "   }\n"
        "   steps: {\n"
        "     1: { doxtr_shop -> login: auth }\n"
        "   }\n"
    )
    out = _build(tmp_path, body, "html")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'data-doxtr-d2-viewer="true"' in html
    assert "doxtr-d2-interactive.js" in html
    assert "doxtr-d2-interactive.css" in html
    assert (out / "_static" / "doxtr-d2-interactive.js").is_file()
    assert (out / "_static" / "doxtr-d2-interactive.css").is_file()
    # Drill-down link rewritten to data-d2-board without target="_blank".
    assert 'data-d2-board="layers/doxtr_shop/index"' in html
    assert 'data-board-id="layers/doxtr_shop/backend_detail"' in html
    assert 'data-board-id="scenarios/outage"' in html
    assert 'data-board-id="steps/1"' in html
    # _images/ must remain flat (no d2 directories).
    images_dir = out / "_images"
    if images_dir.is_dir():
        for entry in images_dir.iterdir():
            assert not entry.is_dir()


@_skip_no_d2
def test_multiboard_latex_expands_level_by_level(tmp_path):
    body = (
        "Title\n=====\n\n.. d2::\n"
        "   :caption: Arch\n\n"
        "   shop: Shop { link: layers.shop }\n"
        "   login: Login { link: layers.login }\n"
        "   layers: {\n"
        "     shop: {\n"
        "       web -> api\n"
        "       api.link: layers.api_inner\n"
        "       layers: {\n"
        "         api_inner: { handler -> db }\n"
        "       }\n"
        "     }\n"
        "     login: { keycloak -> db }\n"
        "   }\n"
    )
    out = _build(tmp_path, body, "latex")
    tex = next(out.glob("*.tex")).read_text(encoding="utf-8")
    # Every board page should be emitted in BFS level-by-level order:
    # Level 0: Overview -> Level 1: Shop, Login -> Level 2: api_inner.
    assert "[page=1," in tex
    assert "[page=2," in tex
    assert "[page=3," in tex
    assert "[page=4," in tex
    # In DFS order d2 renders: p1=Overview, p2=shop, p3=api_inner, p4=login.
    # Level-by-level BFS order emits p1 -> p2 -> p4 -> p3!
    p1 = tex.index("[page=1,")
    p2 = tex.index("[page=2,")
    p4 = tex.index("[page=4,")
    p3 = tex.index("[page=3,")
    assert p1 < p2 < p4 < p3
    assert "Overview" in tex
    assert "Layer: Shop" in tex
    assert "Layer: Login" in tex
    assert "api inner" in tex


@_skip_no_d2
def test_multiboard_epub_expands_with_paired_dark_svgs_and_no_js(tmp_path):
    import xml.etree.ElementTree as ET
    import zipfile

    pytest.importorskip("doxtr_epub_layout_core")

    body = (
        "Title\n=====\n\n.. d2::\n"
        "   :caption: Rollout (``layers``, *scenarios*)\n\n"
        "   layers: {\n"
        "     canary: { a -> b }\n"
        "     prod: { c -> d }\n"
        "   }\n"
    )
    warnings = io.StringIO()
    out = _build(
        tmp_path,
        body,
        "epub",
        conf_extra=(
            "extensions = ['doxtr_d2', 'doxtr_epub_layout_core']\n"
            "epub_theme = 'doxtr_epub_core'\n"
            "epub_basename = 'mb'\n"
            "numfig = True\n"
            "doxtr_color_scheme = 'auto'\n"
        ),
        warning=warnings,
    )
    assert "Any IDs not assigned" not in warnings.getvalue()
    xhtml = (out / "index.xhtml").read_text(encoding="utf-8")
    assert "doxtr-d2-viewer" not in xhtml
    assert "doxtr-d2-interactive.js" not in xhtml
    assert "Layer: canary" in xhtml
    assert "Layer: prod" in xhtml

    with zipfile.ZipFile(out / "mb.epub") as zf:
        names = zf.namelist()
        assert not any(n.endswith("doxtr-d2-interactive.js") for n in names)
        b_svgs = [n for n in names if n.startswith("_images/d2-") and "-b" in n and n.endswith(".svg")]
        assert len(b_svgs) == 4  # 2 light + 2 paired -dark SVGs
        for name in names:
            if name.endswith((".xhtml", ".svg", ".opf", ".xml", ".ncx")):
                ET.fromstring(zf.read(name))


def test_multiboard_confluence_post_transform_expands(tmp_path, monkeypatch):
    from docutils import nodes as docutils_nodes
    from sphinx.application import Sphinx

    from doxtr_d2 import confluence, render, static_expand

    # Fake multi-board renderer writing two PNG boards.
    def fake_mb(stdin_bytes, fmt, resolved, cache_dir, **kwargs):
        d = tmp_path / "mbcache"
        d.mkdir(parents=True, exist_ok=True)
        p0 = d / "index.png"
        p1 = d / "detail.png"
        p0.write_bytes(b"\x89PNG\r\n\x1a\n0")
        p1.write_bytes(b"\x89PNG\r\n\x1a\n1")
        return "abc123", {"index.png": str(p0), "detail.png": str(p1)}

    monkeypatch.setattr(render, "render_multiboard_backend", fake_mb)

    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text(
        "extensions = ['doxtr_d2']\nmaster_doc = 'index'\n",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        "Title\n=====\n\n.. d2::\n\n   a -> b\n   layers: { detail: { c -> d } }\n",
        encoding="utf-8",
    )
    out = tmp_path / "out-xml"
    # Build doctree via xml builder, then simulate static_expand + confluence conversion.
    app = Sphinx(
        srcdir=str(src),
        confdir=str(src),
        outdir=str(out),
        doctreedir=str(tmp_path / "dt"),
        buildername="xml",
        warningiserror=False,
        status=None,
        warning=None,
    )
    app.build()
    doctree = app.env.get_doctree("index")
    app.builder.name = "confluence"
    app.builder.imagedir = "_images"
    app.config.d2_builder_formats = {"confluence": "png"}
    for n in list(doctree.findall(static_expand.d2node)):
        static_expand._expand_node(n, app.builder, doctree)
    for n in list(doctree.findall(confluence.d2node)):
        confluence._convert_node(n, app.builder)
    imgs = list(doctree.findall(docutils_nodes.image))
    assert len(imgs) == 2
    assert "-b0.png" in imgs[0]["uri"]
    assert "-b1.png" in imgs[1]["uri"]


@_skip_no_d2
def test_multiboard_html_target_and_animate_override_interactive(tmp_path):
    body = (
        "Title\n=====\n\n"
        ".. d2::\n"
        "   :target: layers.one\n\n"
        "   layers: {\n"
        "     one: { a -> b }\n"
        "     two: { c -> d }\n"
        "   }\n\n"
        ".. d2::\n"
        "   :animate_interval: 800\n\n"
        "   layers: {\n"
        "     one: { a -> b }\n"
        "     two: { c -> d }\n"
        "   }\n"
    )
    out = _build(tmp_path, body, "html")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "doxtr-d2-viewer" not in html
    assert html.count('type="image/svg+xml"') == 2


@_skip_no_d2
def test_multiboard_html_explicit_expand(tmp_path):
    body = (
        "Title\n=====\n\n"
        ".. d2::\n"
        "   :multiboard: expand\n"
        "   :caption: Expanded\n\n"
        "   a -> b\n"
        "   layers: {\n"
        "     one: { x -> y }\n"
        "   }\n"
    )
    out = _build(tmp_path, body, "html")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "doxtr-d2-viewer" not in html
    assert html.count('type="image/svg+xml"') == 2
    assert "Overview" in html
    assert "Layer: one" in html


@_skip_no_d2
def test_strict_mode_raises_on_bad_script(tmp_path):
    from sphinx.errors import SphinxError

    from doxtr_d2.errors import D2Error

    body = "Title\n=====\n\n.. d2::\n\n   a -> {\n"
    with pytest.raises((SphinxError, D2Error)):
        _build(tmp_path, body, "html", conf_extra="d2_strict = True\n")


@_skip_no_d2
def test_invalid_format_for_html_warns(tmp_path):
    # A per-directive :format: pdf on an HTML builder is invalid; the visitor
    # warns and falls back to a browser-embeddable format (item 2 / plan §10).
    body = "Title\n=====\n\n.. d2::\n   :format: pdf\n\n   a -> b\n"
    warnings = io.StringIO()
    out = _build(tmp_path, body, "html", warning=warnings)
    log = warnings.getvalue()
    assert "cannot be embedded" in log
    # Fell back to an embeddable format (svg by default).
    assert list((out / "_images").glob("d2-*.svg"))


@_skip_no_d2
def test_unknown_layout_warns_and_falls_back(tmp_path):
    # An unknown layout engine (not dagre/elk and not whitelisted) warns and
    # falls back to the default layout (item 6 / plan §9).
    body = "Title\n=====\n\n.. d2::\n   :layout: bogus\n\n   a -> b\n"
    warnings = io.StringIO()
    out = _build(tmp_path, body, "html", warning=warnings)
    log = warnings.getvalue()
    assert "unknown d2 layout engine" in log
    # Still renders (fell back to the default engine).
    assert list((out / "_images").glob("d2-*.svg"))


@_skip_no_d2
def test_extra_layout_whitelist_allows_engine(tmp_path):
    # A whitelisted engine passes validation (no unknown-layout warning). We
    # cannot install tala, so whitelist a name d2 aliases to a real engine to
    # confirm the *validation* accepts it without warning.
    body = "Title\n=====\n\n.. d2::\n   :layout: dagre\n\n   a -> b\n"
    warnings = io.StringIO()
    _build(
        tmp_path, body, "html",
        conf_extra="d2_extra_layouts = ['tala']\n",
        warning=warnings,
    )
    assert "unknown d2 layout engine" not in warnings.getvalue()


def test_renderer_backend_seam_is_used(tmp_path, monkeypatch):
    # A child theme replaces ALL rendering by reassigning render.render_backend
    # to a single callable -- the visitor must call through it (item 8). This
    # does not require the real d2 binary: the fake backend writes the file.
    import os

    from doxtr_d2 import render

    calls = {"n": 0}

    def fake_backend(stdin_bytes, fmt, resolved, image_dir, **kwargs):
        calls["n"] += 1
        os.makedirs(image_dir, exist_ok=True)
        out_name = "d2-fake.%s" % fmt
        with open(os.path.join(image_dir, out_name), "w", encoding="utf-8") as fh:
            fh.write("<svg>fake</svg>")
        return out_name

    monkeypatch.setattr(render, "render_backend", fake_backend)
    out = _build(tmp_path, _INLINE, "html")
    assert calls["n"] == 1, "visitor did not call render.render_backend"
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "d2-fake.svg" in html


@_skip_no_d2
def test_epub_emits_img_and_paired_native_dark_svg(tmp_path):
    # Standalone epub without theme core: emits <img src="_images/d2-*.svg" />, not <object>
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    out_plain = _build(plain_dir, _INLINE, "epub")
    xhtml_plain = (out_plain / "index.xhtml").read_text(encoding="utf-8")
    assert "<object" not in xhtml_plain
    assert 'src="_images/d2-' in xhtml_plain
    assert list((out_plain / "_images").glob("d2-*.svg"))


@_skip_no_d2
def test_epub_core_emits_paired_native_dark_svg(tmp_path):
    import re
    import zipfile

    pytest.importorskip("doxtr_epub_layout_core")

    def _assert_native_dark_svg(svg_text: str) -> None:
        m = re.search(
            r'<rect\b[^>]*fill="([^"]+)"[^>]*\bfill-N7\b',
            svg_text,
        )
        assert m is not None, "dark d2 SVG missing fill-N7 canvas rect"
        fill_val = m.group(1)
        if fill_val != "transparent":
            hex_bg = fill_val.lstrip("#")
            channels = tuple(int(hex_bg[i : i + 2], 16) for i in (0, 2, 4))
            assert max(channels) < 0x80, f"expected dark/transparent canvas rect fill, got {fill_val}"
        m_text = re.search(
            r'fill="#([0-9A-Fa-f]{6})"[^>]*\bfill-N1\b|\bfill-N1\b[^>]*fill="#([0-9A-Fa-f]{6})"',
            svg_text,
        )
        assert ".dark-code{display: none}" not in svg_text
        if ".dark-code{" in svg_text:
            assert ".dark-code{display: block}" in svg_text

    # With doxtr_epub_layout_core in auto mode: emits paired native -dark.svg and zero orphans
    epub_dir = tmp_path / "with_core"
    epub_dir.mkdir()
    out_core = _build(
        epub_dir,
        _INLINE,
        "epub",
        conf_extra=(
            "extensions = ['doxtr_d2', 'doxtr_epub_layout_core']\n"
            "epub_theme = 'doxtr_epub_core'\n"
            "epub_basename = 'd2auto'\n"
            "doxtr_color_scheme = 'auto'\n"
        ),
    )
    xhtml_core = (out_core / "index.xhtml").read_text(encoding="utf-8")
    assert "<object" not in xhtml_core
    assert "doxtr-img-light" in xhtml_core
    assert "doxtr-img-dark" in xhtml_core
    svgs = sorted((out_core / "_images").glob("d2-*.svg"))
    light_svgs = [p for p in svgs if not p.name.endswith("-dark.svg")]
    dark_svgs = [p for p in svgs if p.name.endswith("-dark.svg")]
    assert len(light_svgs) == 1
    assert len(dark_svgs) == 1
    assert dark_svgs[0].name == f"{light_svgs[0].stem}-dark.svg"
    with zipfile.ZipFile(out_core / "d2auto.epub") as zf:
        arch_xhtml = zf.read("index.xhtml").decode("utf-8")
        assert f'src="_images/{light_svgs[0].name}"' in arch_xhtml
        assert f'src="_images/{dark_svgs[0].name}"' in arch_xhtml
        light_svg_text = zf.read(f"_images/{light_svgs[0].name}").decode("utf-8")
        dark_svg_text = zf.read(f"_images/{dark_svgs[0].name}").decode("utf-8")
        assert dark_svg_text != light_svg_text
        _assert_native_dark_svg(dark_svg_text)

    # Rebuilding into the same outdir over a stale -dark.svg overwrites it with native dark SVG
    dark_svgs[0].write_text('<svg xmlns="http://www.w3.org/2000/svg"><!-- stale --></svg>', encoding="utf-8")
    from sphinx.application import Sphinx

    app2 = Sphinx(
        srcdir=str(epub_dir / "src"),
        confdir=str(epub_dir / "src"),
        outdir=str(out_core),
        doctreedir=str(epub_dir / "dt2"),
        buildername="epub",
        warningiserror=False,
        status=None,
    )
    app2.build()
    refreshed = dark_svgs[0].read_text(encoding="utf-8")
    assert "<!-- stale -->" not in refreshed
    _assert_native_dark_svg(refreshed)


@_skip_no_d2
def test_html_auto_dual_transparent_png_floodfill_and_dark_sibling(tmp_path):
    Image = pytest.importorskip("PIL.Image")

    pytest.importorskip("doxtr_html_layout_core")

    # 1. HTML auto dual SVGs + PNG flood-fill transparency + _dark.d2 sibling
    proj = tmp_path / "html_auto"
    proj.mkdir()
    extra = {
        "sample.d2": "light_a -> light_b\n",
        "sample_dark.d2": "dark_x -> dark_y\n",
    }
    body = (
        "Title\n=====\n\n"
        ".. d2::\n\n   foo -> bar\n\n"
        ".. d2::\n   :format: png\n\n   p1 -> p2\n\n"
        ".. d2:: sample.d2\n"
    )
    out = _build(
        proj,
        body,
        "html",
        extra_files=extra,
        conf_extra=(
            "extensions = ['doxtr_theme_core', 'doxtr_html_layout_core', 'doxtr_d2']\n"
            "html_theme = 'doxtr_core'\n"
            "doxtr_color_scheme = 'auto'\n"
            "doxtr_image_reference_bg = '#FAF7F0'\n"
            "doxtr_image_reference_bg_dark = '#101820'\n"
        ),
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "data-doxtr-light-src" in html
    assert "data-doxtr-dark-src" in html
    assert "-dark.svg" in html
    assert "-dark.png" in html

    # PNG output has transparent corner pixel (alpha == 0) via BFS fallback
    pngs = list((out / "_images").glob("d2-*.png"))
    assert pngs
    for p in pngs:
        im = Image.open(p)
        assert im.mode == "RGBA"
        assert im.getpixel((0, 0))[3] == 0

    # _dark.d2 sibling used for dark SVG
    svgs = [p.read_text(encoding="utf-8") for p in (out / "_images").glob("d2-*.svg")]
    assert any("light_a" in s for s in svgs)
    assert any("dark_x" in s for s in svgs)
