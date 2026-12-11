"""Unit tests for :mod:`doxtr_d2.darkmode` (theme-overrides + fallback chain)."""

from __future__ import annotations

from doxtr_d2 import darkmode
from tests.conftest import FakeBuilder, FakeConfig


_CTX = {
    "active": True,
    "strategy": "invert",
    "palette": {
        "primary": "#3366FF",
        "secondary": "#FF8800",
        "info": "#00AACC",
        "success": "#22AA55",
        "warning": "#FFCC00",
        "danger": "#FF3333",
        "page": "#1A1A1A",
    },
    "text_color": "#DBDBDB",
    "page_color": "#1A1A1A",
}


# --------------------------------------------------------------------------- #
# build_theme_overrides -- structure, ramp, palette mapping
# --------------------------------------------------------------------------- #


def test_all_required_slots_present():
    ov = darkmode.build_theme_overrides(_CTX)
    for slot in darkmode.REQUIRED_SLOTS:
        assert slot in ov, "missing required slot %s" % slot
    # Recommended full set.
    for slot in ("N1", "N2", "N3", "N4", "N5", "N6", "N7", "B1", "B2", "B4", "AA2"):
        assert slot in ov


def test_n7_is_page_color():
    ov = darkmode.build_theme_overrides(_CTX)
    assert ov["N7"].upper() == "#1A1A1A"


def test_n1_is_text_color():
    ov = darkmode.build_theme_overrides(_CTX)
    assert ov["N1"].upper() == "#DBDBDB"


def test_neutral_ramp_is_monotonic_dark_to_light():
    ov = darkmode.build_theme_overrides(_CTX)
    lums = [darkmode.relative_luminance(ov["N%d" % i]) for i in range(1, 8)]
    # N1 (text) is lightest, N7 (page) darkest on a dark page; ramp descends.
    assert lums[0] > lums[-1], "ramp not inverted: N1 should be lighter than N7"
    # Monotonic non-increasing (allow tiny float wobble).
    for a, b in zip(lums, lums[1:]):
        assert a >= b - 1e-6, "ramp not monotonic: %r" % lums


def test_accent_slots_derive_from_palette():
    ov = darkmode.build_theme_overrides(_CTX)
    # B2 is the primary accent (or nudged to text if contrast too low).
    assert ov["B2"] in ("#3366FF", "#DBDBDB")
    # AA2 secondary.
    assert ov["AA2"] in ("#FF8800", "#DBDBDB")


def test_contrast_guard_nudges_unreadable_label():
    # A near-black primary would be unreadable on the dark page; the guard nudges
    # the label slot toward the text color.
    ctx = dict(_CTX, palette=dict(_CTX["palette"], primary="#050505"))
    ov = darkmode.build_theme_overrides(ctx)
    assert ov["B2"].upper() == "#DBDBDB"


def test_build_theme_overrides_is_total_with_minimal_ctx():
    # Missing palette entries fall back sensibly; the function is total.
    ov = darkmode.build_theme_overrides({"active": True})
    for slot in darkmode.REQUIRED_SLOTS:
        assert slot in ov


# --------------------------------------------------------------------------- #
# color helpers
# --------------------------------------------------------------------------- #


def test_lerp_endpoints():
    assert darkmode.lerp_color("#000000", "#FFFFFF", 0.0).upper() == "#000000"
    assert darkmode.lerp_color("#000000", "#FFFFFF", 1.0).upper() == "#FFFFFF"
    mid = darkmode.lerp_color("#000000", "#FFFFFF", 0.5)
    assert mid.upper() in ("#7F7F7F", "#808080")


def test_darken():
    assert darkmode.relative_luminance(darkmode.darken("#FF0000", 0.5)) < (
        darkmode.relative_luminance("#FF0000")
    )


def test_contrast_ratio_symmetry():
    assert abs(
        darkmode.contrast_ratio("#000000", "#FFFFFF")
        - darkmode.contrast_ratio("#FFFFFF", "#000000")
    ) < 1e-9
    assert darkmode.contrast_ratio("#000000", "#FFFFFF") > 20


# --------------------------------------------------------------------------- #
# render_theme_overrides_block
# --------------------------------------------------------------------------- #


def test_render_block_shape():
    block = darkmode.render_theme_overrides_block({"N1": "#DBDBDB", "N7": "#1A1A1A"})
    assert "vars: {" in block
    assert "d2-config: {" in block
    assert "theme-overrides: {" in block
    assert 'N1: "#DBDBDB"' in block
    assert 'N7: "#1A1A1A"' in block


# --------------------------------------------------------------------------- #
# resolve_base_theme
# --------------------------------------------------------------------------- #


def test_resolve_base_theme_light_default():
    config = FakeConfig(d2_theme=5, d2_dark_theme=200)
    assert darkmode.resolve_base_theme({}, config, dark=False) == 5


def test_resolve_base_theme_dark_default():
    config = FakeConfig(d2_theme=0, d2_dark_theme=200)
    assert darkmode.resolve_base_theme({}, config, dark=True) == 200


def test_resolve_base_theme_directive_beats_config():
    config = FakeConfig(d2_theme=0, d2_dark_theme=200)
    assert darkmode.resolve_base_theme({"theme": 7}, config, dark=False) == 7
    assert darkmode.resolve_base_theme({"dark_theme": 8}, config, dark=True) == 8


# --------------------------------------------------------------------------- #
# build_injection -- fallback chain
# --------------------------------------------------------------------------- #


def test_light_build_no_overrides_when_transparent_false(monkeypatch):
    # Force "not dark" and explicit d2_transparent=False -> no overrides block.
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: False)
    config = FakeConfig(d2_theme=3, d2_match_page_background=False, d2_transparent=False)
    builder = FakeBuilder(name="html", config=config)
    prefix, base = darkmode.build_injection(builder, config, {})
    assert prefix == ""
    assert base == 3


def test_default_transparent_overrides_n7_while_keeping_contrast():
    ov = darkmode.build_theme_overrides(_CTX, transparent=True)
    assert ov["N7"] == "transparent"
    assert ov["N1"].upper() == "#DBDBDB"


def test_dark_build_injects_overrides(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: True)
    monkeypatch.setattr(darkmode, "resolve_dark_context", lambda c: _CTX)
    config = FakeConfig(
        d2_dark_theme=200,
        d2_match_page_background=False,
        d2_dark_theme_overrides={},
        d2_transparent=False,
    )
    builder = FakeBuilder(name="latex", config=config)
    prefix, base = darkmode.build_injection(builder, config, {})
    assert base == 200
    assert "theme-overrides: {" in prefix
    assert "#1A1A1A" in prefix  # N7 = page

    # Default d2_transparent=None sets N7 to transparent even in dark PDF/SVG
    config_trans = FakeConfig(
        d2_dark_theme=200,
        d2_match_page_background=False,
        d2_dark_theme_overrides={},
    )
    prefix_t, _ = darkmode.build_injection(builder, config_trans, {})
    assert 'N7: "transparent"' in prefix_t


def test_dark_build_without_context_uses_base_theme_only(monkeypatch):
    # Core reports dark active but no context/palette -> base dark theme, no block when opaque.
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: True)
    monkeypatch.setattr(darkmode, "resolve_dark_context", lambda c: None)
    config = FakeConfig(
        d2_dark_theme=200,
        d2_match_page_background=False,
        d2_dark_theme_overrides={},
        d2_transparent=False,
    )
    builder = FakeBuilder(name="latex", config=config)
    prefix, base = darkmode.build_injection(builder, config, {})
    assert base == 200
    assert prefix == ""


def test_user_overrides_deep_merged(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: True)
    monkeypatch.setattr(darkmode, "resolve_dark_context", lambda c: _CTX)
    config = FakeConfig(
        d2_dark_theme=200,
        d2_match_page_background=False,
        d2_dark_theme_overrides={"B2": "#ABCDEF"},
    )
    builder = FakeBuilder(name="latex", config=config)
    prefix, _ = darkmode.build_injection(builder, config, {})
    assert "#ABCDEF" in prefix


def test_dark_source_swapped_skips_generated_overrides(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: True)
    monkeypatch.setattr(darkmode, "resolve_dark_context", lambda c: _CTX)
    config = FakeConfig(
        d2_dark_theme=200,
        d2_match_page_background=False,
        d2_dark_theme_overrides={},
    )
    builder = FakeBuilder(name="latex", config=config)
    prefix, _ = darkmode.build_injection(
        builder, config, {}, dark_source_swapped=True
    )
    # Hand-authored _dark file speaks for itself; no generated block.
    assert prefix == ""


def test_page_background_match_light_mode(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: False)
    config = FakeConfig(
        d2_theme=0,
        d2_match_page_background=True,
        d2_transparent=False,
        doxtr_adaptation_state={"active": True, "actual_page": "#F5F0E8"},
    )
    builder = FakeBuilder(name="latex", config=config)
    prefix, _ = darkmode.build_injection(builder, config, {})
    assert "#F5F0E8" in prefix
    assert "N7" in prefix


def test_page_background_ignored_when_white(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: False)
    config = FakeConfig(
        d2_theme=0,
        d2_match_page_background=True,
        d2_transparent=False,
        doxtr_adaptation_state={"active": True, "actual_page": "#FFFFFF"},
    )
    builder = FakeBuilder(name="latex", config=config)
    prefix, _ = darkmode.build_injection(builder, config, {})
    assert prefix == ""


# --------------------------------------------------------------------------- #
# ensure_d2_swap_extension
# --------------------------------------------------------------------------- #


def test_ensure_d2_swap_extension_appends():
    config = FakeConfig(doxtr_dark_file_swap_extra_extensions=[])
    darkmode.ensure_d2_swap_extension(None, config)
    assert ".d2" in config.doxtr_dark_file_swap_extra_extensions


def test_ensure_d2_swap_extension_idempotent():
    config = FakeConfig(doxtr_dark_file_swap_extra_extensions=[".d2"])
    darkmode.ensure_d2_swap_extension(None, config)
    assert config.doxtr_dark_file_swap_extra_extensions.count(".d2") == 1


def test_core_capabilities_shape():
    caps = darkmode.core_capabilities()
    # Either empty (core absent) or a full map of the required symbols.
    assert caps == {} or set(caps) == set(darkmode.REQUIRED_CORE_SYMBOLS)


def test_dark_injection_active_for_epub(monkeypatch):
    if not darkmode.HAVE_CORE or darkmode.is_dark_mode_active is None:
        return
    monkeypatch.setattr(darkmode, "is_dark_mode_active", lambda c: True)
    config = FakeConfig(d2_use_theme_core_palette=True, d2_dark_html=False)
    assert darkmode.dark_injection_active(FakeBuilder(name="epub"), config) is True
    assert darkmode.dark_injection_active(FakeBuilder(name="html"), config) is False


def test_build_injection_force_dark_preserves_dark_n7_when_opaque(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: False)
    monkeypatch.setattr(darkmode, "resolve_theme_dark_context", lambda c: _CTX)
    config = FakeConfig(
        d2_theme=0,
        d2_dark_theme=200,
        d2_match_page_background=True,
        d2_transparent=False,
        doxtr_adaptation_state={"active": True, "actual_page": "#FAF8FC"},
    )
    builder = FakeBuilder(name="epub", config=config)
    prefix, base = darkmode.build_injection(builder, config, {}, force_dark=True)
    assert base == 200
    assert "theme-overrides: {" in prefix
    assert 'N7: "#1A1A1A"' in prefix
    assert "#FAF8FC" not in prefix


def test_build_interactive_html_injection_embeds_light_and_dark(monkeypatch):
    monkeypatch.setattr(darkmode, "dark_injection_active", lambda b, c: False)
    monkeypatch.setattr(darkmode, "resolve_theme_dark_context", lambda c: _CTX)
    config = FakeConfig(
        d2_theme=0,
        d2_dark_theme=200,
        d2_use_theme_core_palette=True,
        d2_match_page_background=True,
        d2_transparent=False,
        doxtr_adaptation_state={"active": True, "actual_page": "#F5F0E8"},
    )
    builder = FakeBuilder(name="html", config=config)
    prefix, base = darkmode.build_interactive_html_injection(builder, config, {})
    assert base == 0
    assert "theme-id: 0" in prefix
    assert "dark-theme-id: 200" in prefix
    assert "theme-overrides: {" in prefix
    assert "#F5F0E8" in prefix
    assert "dark-theme-overrides: {" in prefix
    assert "#1A1A1A" in prefix

    # With default d2_transparent=None, both light & dark N7 become transparent
    config_trans = FakeConfig(
        d2_theme=0,
        d2_dark_theme=200,
        d2_use_theme_core_palette=True,
        d2_match_page_background=True,
    )
    prefix_t, _ = darkmode.build_interactive_html_injection(builder, config_trans, {})
    assert prefix_t.count('N7: "transparent"') == 2


def test_build_theme_overrides_grid_dark_neon_orange_and_cyan():
    grid_ctx = {
        "active": True,
        "strategy": "auto",
        "palette": {
            "primary": "#FF8300",
            "secondary": "#00D8FF",
            "info": "#22E5FF",
            "success": "#00E699",
            "warning": "#FFB81C",
            "danger": "#FF4D5A",
            "page": "#060912",
        },
        "text_color": "#EAF4FF",
        "page_color": "#060912",
    }
    ov = darkmode.build_theme_overrides(grid_ctx)
    assert ov["N7"].upper() == "#060912"
    assert ov["N1"].upper() == "#EAF4FF"
    assert ov["B3"].upper() == "#FF8300"
    assert ov["B2"].upper() in ("#FF8300", "#EAF4FF")
    assert ov["AA2"].upper() in ("#00D8FF", "#EAF4FF")
    assert "AA4" in ov

