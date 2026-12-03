"""Unit tests for :mod:`doxtr_d2.directive` via a real Sphinx parse.

Uses a minimal in-tree Sphinx project built with the pseudo-XML ("xml")
builder so no ``d2`` binary is needed -- the directive only *parses* into a
``d2node`` (rendering happens in the builder visitors, which the xml builder
skips). This exercises the arg/content XOR rule, option collection, and the
caption -> figure wrapping.
"""

from __future__ import annotations

import pytest

from doxtr_d2.directive import _flag_or_bool
from doxtr_d2.nodes import d2node


# --------------------------------------------------------------------------- #
# _flag_or_bool (mp truthy convention)
# --------------------------------------------------------------------------- #


def test_flag_or_bool_bare_flag_is_true():
    assert _flag_or_bool(None) is True


@pytest.mark.parametrize("token", ["", "1", "true", "yes", "on", "TRUE", "  yes "])
def test_flag_or_bool_truthy(token):
    assert _flag_or_bool(token) is True


@pytest.mark.parametrize("token", ["0", "false", "no", "off", "OFF"])
def test_flag_or_bool_falsy(token):
    assert _flag_or_bool(token) is False


def test_flag_or_bool_invalid_raises():
    with pytest.raises(ValueError):
        _flag_or_bool("maybe")


# --------------------------------------------------------------------------- #
# Full-parse integration
# --------------------------------------------------------------------------- #


def _make_project(tmp_path, rst_body, extra_files=None):
    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text(
        "extensions = ['doxtr_d2']\n"
        "master_doc = 'index'\n"
        "exclude_patterns = ['_build']\n",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(rst_body, encoding="utf-8")
    for name, content in (extra_files or {}).items():
        (src / name).write_text(content, encoding="utf-8")
    return src


def _build_doctree(tmp_path, rst_body, extra_files=None):
    from sphinx.application import Sphinx

    src = _make_project(tmp_path, rst_body, extra_files)
    out = tmp_path / "out"
    doctree = tmp_path / "doctree"
    app = Sphinx(
        srcdir=str(src),
        confdir=str(src),
        outdir=str(out),
        doctreedir=str(doctree),
        buildername="xml",
        warningiserror=False,
        status=None,
        warning=None,
    )
    app.build()
    return app.env.get_doctree("index")


def _find_d2nodes(doctree):
    return list(doctree.findall(d2node))


def test_inline_content_parses_to_d2node(tmp_path):
    body = "Title\n=====\n\n.. d2::\n\n   a -> b\n"
    doctree = _build_doctree(tmp_path, body)
    nodes = _find_d2nodes(doctree)
    assert len(nodes) == 1
    assert nodes[0]["source"] == "inline"
    assert "a -> b" in nodes[0]["d2_script"]


def test_file_argument_parses_to_d2node(tmp_path):
    body = "Title\n=====\n\n.. d2:: diagram.d2\n"
    doctree = _build_doctree(
        tmp_path, body, extra_files={"diagram.d2": "x -> y\n"}
    )
    nodes = _find_d2nodes(doctree)
    assert len(nodes) == 1
    assert nodes[0]["source"] == "file"
    assert nodes[0]["d2_file"].endswith("diagram.d2")


def test_both_arg_and_content_skipped(tmp_path):
    body = "Title\n=====\n\n.. d2:: diagram.d2\n\n   a -> b\n"
    doctree = _build_doctree(
        tmp_path, body, extra_files={"diagram.d2": "x -> y\n"}
    )
    # Mutually exclusive -> directive returns [] (skipped).
    assert _find_d2nodes(doctree) == []


def test_neither_arg_nor_content_skipped(tmp_path):
    body = "Title\n=====\n\n.. d2::\n"
    doctree = _build_doctree(tmp_path, body)
    assert _find_d2nodes(doctree) == []


def test_options_collected(tmp_path):
    body = (
        "Title\n=====\n\n"
        ".. d2::\n"
        "   :layout: elk\n"
        "   :pad: 50\n"
        "   :sketch:\n"
        "   :multiboard: expand\n"
        "   :theme: 4\n\n"
        "   a -> b\n"
    )
    doctree = _build_doctree(tmp_path, body)
    node = _find_d2nodes(doctree)[0]
    opts = node["options"]
    assert opts["layout"] == "elk"
    assert opts["pad"] == 50
    assert opts["sketch"] is True
    assert opts["multiboard"] == "expand"
    assert opts["theme"] == 4


def test_caption_wraps_in_figure(tmp_path):
    from docutils import nodes as docutils_nodes

    body = (
        "Title\n=====\n\n"
        ".. d2::\n"
        "   :caption: My *diagram*\n\n"
        "   a -> b\n"
    )
    doctree = _build_doctree(tmp_path, body)
    figures = list(doctree.findall(docutils_nodes.figure))
    assert len(figures) == 1
    # The figure contains a d2node and a caption.
    assert any(isinstance(c, d2node) for c in figures[0].children)
    captions = list(figures[0].findall(docutils_nodes.caption))
    assert captions and captions[0].astext().startswith("My")
