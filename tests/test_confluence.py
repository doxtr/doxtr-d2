"""Tests for Confluence macro, SVG, and PNG handling in doxtr-d2."""

from __future__ import annotations

from pathlib import Path

from docutils import nodes as docutils_nodes
import pytest
from sphinx.application import Sphinx

from doxtr_d2 import confluence


def test_d2_confluence_macro_and_svg_mode(tmp_path: Path, monkeypatch) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text(
        "\n".join(
            [
                "extensions = ['doxtr_d2']",
                "master_doc = 'index'",
                "d2_confluence_macro = 'd2diag'",
            ]
        ),
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        "Title\n=====\n\n.. d2::\n\n   api -> db\n",
        encoding="utf-8",
    )
    app = Sphinx(
        srcdir=str(src),
        confdir=str(src),
        outdir=str(tmp_path / "out"),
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

    for n in list(doctree.findall(confluence.d2node)):
        confluence._convert_node(n, app.builder, app=app)

    raws = list(doctree.findall(docutils_nodes.raw))
    assert len(raws) == 1
    assert 'ac:name="d2diag"' in raws[0].astext()
    assert "api -> db" in raws[0].astext()

    # Without D2 plugin macro, Confluence auto-upgrades to SVG when supports_svg=True
    src2 = tmp_path / "src2"
    src2.mkdir()
    (src2 / "conf.py").write_text(
        "extensions = ['doxtr_d2']\nmaster_doc = 'index'\n",
        encoding="utf-8",
    )
    (src2 / "index.rst").write_text(
        "Title\n=====\n\n.. d2::\n\n   a -> b\n",
        encoding="utf-8",
    )
    seen_fmts: list[str] = []

    def _fake_render(node, builder, fmt, *, force_dark=False):
        seen_fmts.append(fmt)
        out_dir = Path(builder.outdir) / builder.imagedir
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"fake.{fmt}").write_text(
            '<svg viewBox="0 0 200 100"><rect width="10" height="10"/></svg>',
            encoding="utf-8",
        )
        return f"fake.{fmt}"

    monkeypatch.setattr(confluence, "_render_to_image", _fake_render)
    app2 = Sphinx(
        srcdir=str(src2),
        confdir=str(src2),
        outdir=str(tmp_path / "out2"),
        doctreedir=str(tmp_path / "dt2"),
        buildername="xml",
        warningiserror=False,
        status=None,
        warning=None,
    )
    app2.build()
    doctree2 = app2.env.get_doctree("index")
    app2.builder.name = "confluence"
    app2.builder.imagedir = "_images"
    app2.config.doxtr_confluence_svg = True

    for n in list(doctree2.findall(confluence.d2node)):
        confluence._convert_node(n, app2.builder, app=app2)

    assert seen_fmts == ["svg"]
    imgs = list(doctree2.findall(docutils_nodes.image))
    assert len(imgs) == 1
    assert imgs[0]["uri"].endswith("fake.svg")

    # Explicit d2_confluence_mode = "png" preserves raster PNG output
    doctree3 = app2.env.get_doctree("index")
    app2.config.d2_confluence_mode = "png"
    seen_fmts.clear()
    for n in list(doctree3.findall(confluence.d2node)):
        confluence._convert_node(n, app2.builder, app=app2)
    assert seen_fmts == ["png"]


def test_d2_confluence_detects_theme_core_plugin_map(tmp_path: Path) -> None:
    pytest.importorskip("doxtr_theme_core.confluence")

    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text(
        "\n".join(
            [
                "extensions = ['doxtr_theme_core', 'doxtr_d2']",
                "master_doc = 'index'",
                "doxtr_confluence_plugins = {'d2': 'd2'}",
            ]
        ),
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        "Title\n=====\n\n.. d2::\n\n   client -> server\n",
        encoding="utf-8",
    )
    app = Sphinx(
        srcdir=str(src),
        confdir=str(src),
        outdir=str(tmp_path / "out"),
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

    for n in list(doctree.findall(confluence.d2node)):
        confluence._convert_node(n, app.builder, app=app)

    raws = list(doctree.findall(docutils_nodes.raw))
    assert len(raws) == 1
    assert 'ac:name="d2"' in raws[0].astext()
    assert "client -> server" in raws[0].astext()
