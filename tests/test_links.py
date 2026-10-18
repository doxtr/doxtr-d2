"""Unit tests for :mod:`doxtr_d2.links` (ref/xlink/scheme handling)."""

from __future__ import annotations

from doxtr_d2 import links
from tests.conftest import FakeBuilder, FakeConfig, FakeDomain, FakeEnv


# --------------------------------------------------------------------------- #
# Scheme policy
# --------------------------------------------------------------------------- #


def test_uri_scheme_extraction():
    assert links.uri_scheme("https://example.com") == "https"
    assert links.uri_scheme("mailto:a@b.com") == "mailto"
    assert links.uri_scheme("x-devonthink-item://abc") == "x-devonthink-item"
    assert links.uri_scheme("//protocol-relative") is None
    assert links.uri_scheme("relative/page.html") is None


def test_is_external_uri():
    assert links.is_external_uri("https://x")
    assert links.is_external_uri("//x")
    assert links.is_external_uri("mailto:a@b")
    assert not links.is_external_uri("page.html")
    assert not links.is_external_uri("../a#b")


def test_denylist_schemes_stripped_by_default():
    assert not links.scheme_allowed("javascript:alert(1)")
    assert not links.scheme_allowed("data:text/html,<script>")
    assert not links.scheme_allowed("vbscript:msgbox")


def test_custom_scheme_allowed_by_default():
    assert links.scheme_allowed("x-devonthink-item://abc")
    assert links.scheme_allowed("obsidian://open?vault=x")
    assert links.scheme_allowed("mailto:a@b")
    assert links.scheme_allowed("https://x")


def test_explicit_allowlist_restricts():
    allowed = ["https", "mailto"]
    assert links.scheme_allowed("https://x", allowed)
    assert links.scheme_allowed("mailto:a@b", allowed)
    assert not links.scheme_allowed("x-devonthink-item://y", allowed)
    # data: opt-in still works when explicitly listed.
    assert links.scheme_allowed("data:x", ["data"])


def test_relative_links_always_allowed():
    assert links.scheme_allowed("page.html")
    assert links.scheme_allowed("../x#y", ["https"])


# --------------------------------------------------------------------------- #
# Role parsing
# --------------------------------------------------------------------------- #


def test_parse_role():
    assert links.parse_role(":ref:`target`") == ("ref", "target")
    assert links.parse_role(":py:class:`X`") == ("py:class", "X")
    assert links.parse_role(":xlink:`id`") == ("xlink", "id")
    assert links.parse_role("https://x") is None
    assert links.parse_role("page.html") is None


# --------------------------------------------------------------------------- #
# rewrite_links -- raw / custom-scheme passthrough
# --------------------------------------------------------------------------- #


def test_custom_scheme_survives_verbatim():
    script = "x: {\n  link: x-devonthink-item://ABC\n}\n"
    builder = FakeBuilder(name="html", config=FakeConfig())
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "x-devonthink-item://ABC" in out
    assert warnings == []


def test_disallowed_scheme_stripped_with_warning():
    script = "x: {\n  link: javascript:alert(1)\n}\n"
    builder = FakeBuilder(name="html", config=FakeConfig())
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "javascript:" not in out
    assert "stripped" in out
    assert len(warnings) == 1
    assert "disallowed URI scheme" in warnings[0]


def test_https_passthrough():
    script = "link: https://example.com\n"
    builder = FakeBuilder(name="html", config=FakeConfig())
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "https://example.com" in out
    assert warnings == []


# --------------------------------------------------------------------------- #
# rewrite_links -- :ref: resolution
# --------------------------------------------------------------------------- #


def _ref_builder(name="html"):
    std = FakeDomain(labels={"my-target": ("other", "sec-id", "Section")})
    env = FakeEnv(std=std, all_docs={"other": {}, "index": {}})
    return FakeBuilder(name=name, config=FakeConfig(), env=env)


def test_ref_resolves_to_relative_uri_in_html():
    script = "node: {\n  link: :ref:`my-target`\n}\n"
    builder = _ref_builder("html")
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "link: other.html#sec-id" in out
    assert warnings == []


def test_ref_dropped_in_latex():
    script = "node: {\n  link: :ref:`my-target`\n}\n"
    builder = _ref_builder("latex")
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "other.html" not in out
    assert "omitted in PDF" in out
    # Dropping an internal link on the PDF path is expected, not a warning.
    assert warnings == []


def test_unresolvable_ref_warns_and_drops():
    script = "node: {\n  link: :ref:`nope`\n}\n"
    builder = _ref_builder("html")
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "link: " not in out.replace("link: #", "")
    assert len(warnings) == 1
    assert "could not be resolved" in warnings[0]


def test_doc_role_resolves_via_docname():
    script = "node: {\n  link: :doc:`other`\n}\n"
    builder = _ref_builder("html")
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "link: other.html" in out
    assert warnings == []


# --------------------------------------------------------------------------- #
# rewrite_links -- :xlink: resolution + graceful degradation
# --------------------------------------------------------------------------- #


def _write_xlink_file(tmp_path, body):
    """Create ``<tmp_path>/xlinks/sample.xlink`` and return (srcdir, xlink_dir)."""
    srcdir = tmp_path / "source"
    xlink_dir = srcdir / "xlinks"
    xlink_dir.mkdir(parents=True)
    (xlink_dir / "sample.xlink").write_text(body, encoding="utf-8")
    return str(srcdir)


def test_xlink_resolves_when_configured(tmp_path):
    srcdir = _write_xlink_file(
        tmp_path, "repo :: Repo :: https://example.com/repo :: code\n"
    )
    script = "node: {\n  link: :xlink:`repo`\n}\n"
    config = FakeConfig(xlink_directory="xlinks")
    env = FakeEnv(srcdir=srcdir)
    builder = FakeBuilder(name="html", config=config, env=env)
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "link: https://example.com/repo" in out
    assert warnings == []


def test_xlink_resolves_without_tags(tmp_path):
    # The optional 4th ``:: tags`` field may be omitted.
    srcdir = _write_xlink_file(
        tmp_path, "repo :: Repo :: https://example.com/repo\n"
    )
    script = "node: {\n  link: :xlink:`repo`\n}\n"
    config = FakeConfig(xlink_directory="xlinks")
    env = FakeEnv(srcdir=srcdir)
    builder = FakeBuilder(name="html", config=config, env=env)
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "link: https://example.com/repo" in out
    assert warnings == []


def test_xlink_unknown_id_warns_and_drops(tmp_path):
    srcdir = _write_xlink_file(
        tmp_path, "repo :: Repo :: https://example.com/repo :: code\n"
    )
    script = "node: {\n  link: :xlink:`nope`\n}\n"
    config = FakeConfig(xlink_directory="xlinks")
    env = FakeEnv(srcdir=srcdir)
    builder = FakeBuilder(name="html", config=config, env=env)
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "https://" not in out
    assert len(warnings) == 1
    assert "xlink" in warnings[0].lower()


def test_xlink_graceful_degradation_when_absent():
    # No xlink_directory config / no .xlink files -> role unresolved, warned,
    # link dropped (doxtr-xlink not installed/configured).
    script = "node: {\n  link: :xlink:`repo`\n}\n"
    builder = FakeBuilder(name="html", config=FakeConfig())
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    assert "https://" not in out
    assert len(warnings) == 1
    assert "xlink" in warnings[0].lower()


# --------------------------------------------------------------------------- #
# One-line constraint (mp-inherited)
# --------------------------------------------------------------------------- #


def test_inline_link_role_not_rewritten():
    # A ``link:`` role on a shared line is NOT matched (own-line constraint).
    script = "x: { link: :ref:`my-target` }\n"
    builder = _ref_builder("html")
    out, warnings = links.rewrite_links(script, docname="index", builder=builder)
    # The line is untouched: the role text is still present verbatim.
    assert ":ref:`my-target`" in out
    assert warnings == []


# --------------------------------------------------------------------------- #
# SVG target=_blank post-processing
# --------------------------------------------------------------------------- #


def test_redirect_links_to_blank_page_adds_target():
    svg = '<a href="page.html">x</a>'
    out = links.redirect_links_to_blank_page(svg)
    assert 'target="_blank"' in out


def test_redirect_links_idempotent():
    svg = '<a href="page.html" target="_self">x</a>'
    out = links.redirect_links_to_blank_page(svg)
    # Already has a target; unchanged.
    assert out.count("target=") == 1
    assert 'target="_self"' in out
