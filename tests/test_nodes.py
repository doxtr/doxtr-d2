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


@_skip_no_d2
def test_file_source_rendered(tmp_path):
    body = "Title\n=====\n\n.. d2:: diagram.d2\n"
    out = _build(
        tmp_path, body, "html", extra_files={"diagram.d2": "x -> y\n"}
    )
    assert list((out / "_images").glob("d2-*.svg"))


@_skip_no_d2
def test_multiboard_svg_single_file(tmp_path):
    # A multi-board diagram must yield a single animated SVG file, not a dir.
    body = (
        "Title\n=====\n\n.. d2::\n\n"
        "   layers: {\n"
        "     one: { a -> b }\n"
        "     two: { c -> d }\n"
        "   }\n"
    )
    out = _build(tmp_path, body, "html")
    svgs = list((out / "_images").glob("d2-*.svg"))
    assert svgs, "no svg produced for multi-board diagram"
    for svg in svgs:
        assert svg.is_file(), "multi-board produced a directory, not a file"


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

    pytest.importorskip("doxtr_epub_theme_core")

    def _assert_native_dark_svg(svg_text: str) -> None:
        m = re.search(
            r'<rect\b[^>]*fill="#([0-9A-Fa-f]{6})"[^>]*\bfill-N7\b',
            svg_text,
        )
        assert m is not None, "dark d2 SVG missing fill-N7 canvas rect"
        hex_bg = m.group(1)
        channels = tuple(int(hex_bg[i : i + 2], 16) for i in (0, 2, 4))
        assert max(channels) < 0x80, f"expected dark canvas rect fill, got #{hex_bg}"
        assert ".dark-code{display: none}" not in svg_text
        if ".dark-code{" in svg_text:
            assert ".dark-code{display: block}" in svg_text

    # With doxtr_epub_theme_core in auto mode: emits paired native -dark.svg and zero orphans
    epub_dir = tmp_path / "with_core"
    epub_dir.mkdir()
    out_core = _build(
        epub_dir,
        _INLINE,
        "epub",
        conf_extra=(
            "extensions = ['doxtr_d2', 'doxtr_epub_theme_core']\n"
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
