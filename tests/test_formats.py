"""Unit tests for :mod:`doxtr_d2.formats` (per-builder + multi-board)."""

from __future__ import annotations

from doxtr_d2 import formats
from tests.conftest import FakeConfig


# --------------------------------------------------------------------------- #
# resolve_format precedence
# --------------------------------------------------------------------------- #


def test_default_builder_formats():
    config = FakeConfig(d2_builder_formats={}, d2_default_format="svg")
    assert formats.resolve_format("html", {}, config) == "svg"
    assert formats.resolve_format("latex", {}, config) == "pdf"
    assert formats.resolve_format("epub", {}, config) == "svg"
    assert formats.resolve_format("confluence", {}, config) == "png"


def test_unknown_builder_falls_back_to_default_format():
    config = FakeConfig(d2_builder_formats={}, d2_default_format="png")
    assert formats.resolve_format("weirdbuilder", {}, config) == "png"


def test_user_builder_formats_override():
    config = FakeConfig(
        d2_builder_formats={"latex": "png", "epub": "png"},
        d2_default_format="svg",
    )
    assert formats.resolve_format("latex", {}, config) == "png"
    assert formats.resolve_format("epub", {}, config) == "png"
    # Unlisted builders keep the built-in default.
    assert formats.resolve_format("html", {}, config) == "svg"


def test_directive_format_beats_config():
    config = FakeConfig(d2_builder_formats={"latex": "png"}, d2_default_format="svg")
    assert formats.resolve_format("latex", {"format": "pdf"}, config) == "pdf"


# --------------------------------------------------------------------------- #
# validate_directive_format
# --------------------------------------------------------------------------- #


def test_validate_rejects_unknown_format():
    err = formats.validate_directive_format("tiff", "html")
    assert err and "unknown" in err


def test_validate_rejects_pdf_for_html():
    err = formats.validate_directive_format("pdf", "html")
    assert err and "cannot be embedded" in err


def test_validate_accepts_svg_for_html():
    assert formats.validate_directive_format("svg", "html") is None
    assert formats.validate_directive_format("png", "epub") is None


def test_validate_accepts_pdf_for_latex():
    assert formats.validate_directive_format("pdf", "latex") is None
    assert formats.validate_directive_format("gif", "latex") is None


# --------------------------------------------------------------------------- #
# validate_layout
# --------------------------------------------------------------------------- #


def test_validate_layout_accepts_builtins():
    config = FakeConfig(d2_extra_layouts=[])
    assert formats.validate_layout("dagre", config) is None
    assert formats.validate_layout("elk", config) is None


def test_validate_layout_rejects_unknown():
    config = FakeConfig(d2_extra_layouts=[])
    err = formats.validate_layout("tala", config)
    assert err and "unknown d2 layout engine" in err


def test_validate_layout_accepts_whitelisted_extra():
    config = FakeConfig(d2_extra_layouts=["tala"])
    assert formats.validate_layout("tala", config) is None


def test_validate_layout_none_or_empty_ok():
    config = FakeConfig(d2_extra_layouts=[])
    assert formats.validate_layout(None, config) is None
    assert formats.validate_layout("", config) is None


# --------------------------------------------------------------------------- #
# is_multiboard
# --------------------------------------------------------------------------- #


def test_is_multiboard_detects_layers():
    assert formats.is_multiboard("layers: {\n  x: { a -> b }\n}")


def test_is_multiboard_detects_scenarios_and_steps():
    assert formats.is_multiboard("scenarios: {\n  x: {}\n}")
    assert formats.is_multiboard("steps: {\n  1: {}\n}")


def test_is_multiboard_false_for_single_board():
    assert not formats.is_multiboard("a -> b: hello")
    # A shape literally named "layer" is not a top-level composition key.
    assert not formats.is_multiboard("layer_diagram -> b")


# --------------------------------------------------------------------------- #
# resolve_multiboard
# --------------------------------------------------------------------------- #


def test_single_board_unchanged():
    config = FakeConfig(d2_multiboard_svg="animate")
    opts, warn = formats.resolve_multiboard("a -> b", "svg", {}, config)
    assert opts == {}
    assert warn is None


def test_multiboard_svg_interactive_default():
    config = FakeConfig(d2_multiboard_svg="interactive")
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "svg", {"animate_interval": 0}, config
    )
    assert not opts.get("animate_interval")
    assert "target" not in opts
    assert warn is None
    assert (
        formats.resolve_multiboard_mode(
            "layers: {}", "svg", {}, config, builder_name="html"
        )
        == "interactive"
    )


def test_multiboard_svg_animate_default():
    config = FakeConfig(d2_multiboard_svg="animate")
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "svg", {"animate_interval": 0}, config
    )
    assert opts["animate_interval"] > 0
    assert warn is None


def test_multiboard_svg_honors_existing_animate():
    config = FakeConfig(d2_multiboard_svg="animate")
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "svg", {"animate_interval": 500}, config
    )
    assert opts["animate_interval"] == 500
    assert warn is None


def test_multiboard_svg_target_beats_animate_default():
    # Under the default 'animate' policy, an explicit :target: is honored
    # BEFORE auto-animate (plan §6 step 7): no animate interval is injected.
    config = FakeConfig(d2_multiboard_svg="animate")
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "svg", {"target": "layers.run"}, config
    )
    assert opts["target"] == "layers.run"
    assert not opts.get("animate_interval")
    assert warn is None


def test_multiboard_svg_explicit_animate_beats_target():
    # An explicit animate_interval is an equally explicit author choice and
    # takes precedence over :target: (animated SVG wins).
    config = FakeConfig(d2_multiboard_svg="animate")
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "svg", {"target": "layers.run", "animate_interval": 800},
        config,
    )
    assert opts["animate_interval"] == 800
    assert opts["target"] == "layers.run"
    assert warn is None


def test_multiboard_svg_target_when_root_policy():
    config = FakeConfig(d2_multiboard_svg="root")
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "svg", {"target": "layers.one"}, config
    )
    assert opts["target"] == "layers.one"
    assert warn is None


def test_multiboard_svg_root_policy_no_target():
    config = FakeConfig(d2_multiboard_svg="root")
    opts, warn = formats.resolve_multiboard("layers: {}", "svg", {}, config)
    assert opts["target"] == ""
    assert warn is None


def test_multiboard_svg_error_policy_warns():
    config = FakeConfig(d2_multiboard_svg="error")
    opts, warn = formats.resolve_multiboard("layers: {}", "svg", {}, config)
    assert opts["target"] == ""
    assert warn and "root board" in warn


def test_multiboard_pdf_warns_when_root_and_no_target():
    config = FakeConfig(d2_multiboard_static="root")
    opts, warn = formats.resolve_multiboard("layers: {}", "pdf", {}, config)
    # PDF: target is left UNSET so d2 emits a valid multipage PDF (--target=''
    # errors on paged export); LaTeX embeds page 1.
    assert "target" not in opts
    assert warn and "first board" in warn


def test_multiboard_pdf_expand_default_no_warning():
    config = FakeConfig(d2_multiboard_static="expand")
    opts, warn = formats.resolve_multiboard("layers: {}", "pdf", {}, config)
    assert "target" not in opts
    assert warn is None
    assert (
        formats.resolve_multiboard_mode(
            "layers: {}", "pdf", {}, config, builder_name="latex"
        )
        == "expand"
    )


def test_multiboard_pdf_honors_target():
    config = FakeConfig()
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "pdf", {"target": "layers.two"}, config
    )
    assert opts["target"] == "layers.two"
    assert warn is None


def test_multiboard_gif_gets_animate_interval():
    config = FakeConfig()
    opts, warn = formats.resolve_multiboard(
        "layers: {}", "gif", {"animate_interval": 0}, config
    )
    assert opts["animate_interval"] > 0
    assert warn is None
