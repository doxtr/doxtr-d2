"""Unit tests for :mod:`doxtr_d2.render` (cache key, argv, subprocess handling).

The real ``d2`` binary is never invoked: ``subprocess.run`` is monkeypatched.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from doxtr_d2 import render
from doxtr_d2.errors import D2Error


# --------------------------------------------------------------------------- #
# compute_cache_key
# --------------------------------------------------------------------------- #


def test_cache_key_stable():
    a = render.compute_cache_key(b"a -> b", {"pad": 100}, "svg", "v0.9.0")
    b = render.compute_cache_key(b"a -> b", {"pad": 100}, "svg", "v0.9.0")
    assert a == b


def test_cache_key_changes_with_stdin():
    a = render.compute_cache_key(b"a -> b", {}, "svg", "v0.9.0")
    b = render.compute_cache_key(b"a -> c", {}, "svg", "v0.9.0")
    assert a != b


def test_cache_key_changes_with_options():
    a = render.compute_cache_key(b"a -> b", {"pad": 100}, "svg", "v0.9.0")
    b = render.compute_cache_key(b"a -> b", {"pad": 50}, "svg", "v0.9.0")
    assert a != b


def test_cache_key_changes_with_format():
    a = render.compute_cache_key(b"a -> b", {}, "svg", "v0.9.0")
    b = render.compute_cache_key(b"a -> b", {}, "pdf", "v0.9.0")
    assert a != b


def test_cache_key_changes_with_d2_version():
    a = render.compute_cache_key(b"a -> b", {}, "svg", "v0.9.0")
    b = render.compute_cache_key(b"a -> b", {}, "svg", "v0.9.1")
    assert a != b


def test_cache_key_option_order_insensitive():
    a = render.compute_cache_key(b"x", {"pad": 1, "scale": 2}, "svg", "v")
    b = render.compute_cache_key(b"x", {"scale": 2, "pad": 1}, "svg", "v")
    assert a == b


# --------------------------------------------------------------------------- #
# build_argv
# --------------------------------------------------------------------------- #


def test_build_argv_basic():
    argv = render.build_argv(
        "d2", "/out/x.svg", {"theme": 0, "layout": "dagre", "pad": 100}, timeout=120
    )
    assert argv[0] == "d2"
    assert "--theme=0" in argv
    assert "--layout=dagre" in argv
    assert "--pad=100" in argv
    assert "--timeout=120" in argv
    assert argv[-2] == "-"
    assert argv[-1] == "/out/x.svg"


def test_build_argv_scale_only_when_positive():
    argv = render.build_argv("d2", "/o.svg", {"scale": -1}, timeout=1)
    assert not any(a.startswith("--scale") for a in argv)
    argv = render.build_argv("d2", "/o.svg", {"scale": 1.5}, timeout=1)
    assert "--scale=1.5" in argv


def test_build_argv_sketch_and_center_flags():
    argv = render.build_argv(
        "d2", "/o.svg", {"sketch": True, "center": True}, timeout=1
    )
    assert "--sketch" in argv
    assert "--center" in argv
    argv = render.build_argv(
        "d2", "/o.svg", {"sketch": False, "center": False}, timeout=1
    )
    assert "--sketch" not in argv
    assert "--center" not in argv


def test_build_argv_target_and_animate():
    argv = render.build_argv(
        "d2",
        "/o.svg",
        {"target": "layers.one", "animate_interval": 1400},
        timeout=1,
        fmt="svg",
    )
    assert "--target=layers.one" in argv
    assert "--animate-interval=1400" in argv


def test_build_argv_animate_included_for_svg():
    argv = render.build_argv(
        "d2", "/o.svg", {"animate_interval": 500}, timeout=1, fmt="svg"
    )
    assert "--animate-interval=500" in argv


def test_build_argv_animate_included_for_gif():
    argv = render.build_argv(
        "d2", "/o.gif", {"animate_interval": 500}, timeout=1, fmt="gif"
    )
    assert "--animate-interval=500" in argv


def test_build_argv_animate_excluded_for_pdf():
    # d2 v0.9.0 errors on --animate-interval for static PDF output; the flag
    # must be dropped (not raised) so the LaTeX/PDF build does not break.
    argv = render.build_argv(
        "d2", "/o.pdf", {"animate_interval": 500}, timeout=1, fmt="pdf"
    )
    assert not any(a.startswith("--animate-interval") for a in argv)


def test_build_argv_animate_excluded_for_png():
    argv = render.build_argv(
        "d2", "/o.png", {"animate_interval": 500}, timeout=1, fmt="png"
    )
    assert not any(a.startswith("--animate-interval") for a in argv)


def test_build_argv_animate_included_when_fmt_unknown():
    # No fmt threaded (None): preserve pre-gate behaviour (emit the flag).
    argv = render.build_argv("d2", "/o.svg", {"animate_interval": 500}, timeout=1)
    assert "--animate-interval=500" in argv


def test_build_argv_empty_target_selects_root():
    # Multi-board root-board selection uses an empty --target.
    argv = render.build_argv("d2", "/o.svg", {"target": ""}, timeout=1)
    assert "--target=" in argv


def test_build_argv_no_xml_tag_and_salt():
    argv = render.build_argv(
        "d2",
        "/o.svg",
        {},
        timeout=1,
        no_xml_tag=True,
        salt="abc123",
    )
    assert "--no-xml-tag" in argv
    assert "--salt=abc123" in argv


def test_render_d2_multiboard_directory_and_cache(monkeypatch, tmp_path):
    _patch_version(monkeypatch)
    calls = {"n": 0}

    def fake_run(argv, **kwargs):
        calls["n"] += 1
        out_path = argv[-1]  # .../out.svg -> d2 creates .../out/
        out_dir = os.path.splitext(out_path)[0]
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "index.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg>root</svg>")
        with open(os.path.join(out_dir, "detail.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg>detail</svg>")
        # Some d2 versions also write a hidden manifest JSON alongside SVGs.
        with open(
            os.path.join(out_dir, ".d2-board-output-manifest-v1.json"),
            "w",
            encoding="utf-8",
        ) as fh:
            fh.write('{"boards": ["index", "detail"]}')
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    key1, files1 = render.render_d2_multiboard(
        b"layers: { detail: { a -> b } }", "svg", {"pad": 40}, str(tmp_path)
    )
    key2, files2 = render.render_d2_multiboard(
        b"layers: { detail: { a -> b } }", "svg", {"pad": 40}, str(tmp_path)
    )
    assert key1 == key2
    assert set(files1) == {"index.svg", "detail.svg"}
    assert files1 == files2
    assert calls["n"] == 1


def test_build_argv_fonts():
    argv = render.build_argv(
        "d2", "/o.svg", {}, fonts={"regular": "/f/reg.ttf"}, timeout=1
    )
    assert "--font-regular=/f/reg.ttf" in argv


# --------------------------------------------------------------------------- #
# render_d2 -- subprocess handling (monkeypatched)
# --------------------------------------------------------------------------- #


class _FakeCompleted:
    def __init__(self, returncode=0, stderr=b""):
        self.returncode = returncode
        self.stderr = stderr
        self.stdout = b""


def _patch_version(monkeypatch):
    monkeypatch.setattr(render, "get_d2_version", lambda binary: "v0.9.0-test")


def test_render_writes_output(monkeypatch, tmp_path):
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        # d2 writes to the last argv element (the temp output path).
        out_path = argv[-1]
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write("<svg>fake</svg>")
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    name = render.render_d2(b"a -> b", "svg", {"pad": 100}, str(tmp_path))
    assert name.startswith("d2-") and name.endswith(".svg")
    assert os.path.isfile(os.path.join(str(tmp_path), name))


def test_render_reuses_cached_output(monkeypatch, tmp_path):
    _patch_version(monkeypatch)
    calls = {"n": 0}

    def fake_run(argv, **kwargs):
        calls["n"] += 1
        with open(argv[-1], "w", encoding="utf-8") as handle:
            handle.write("<svg/>")
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    render.render_d2(b"a -> b", "svg", {"pad": 100}, str(tmp_path))
    render.render_d2(b"a -> b", "svg", {"pad": 100}, str(tmp_path))
    assert calls["n"] == 1  # second call hit the cache


def test_render_missing_binary_raises_d2error(monkeypatch, tmp_path):
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        raise FileNotFoundError("no d2")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(D2Error) as exc:
        render.render_d2(b"x", "svg", {}, str(tmp_path), binary="nope")
    assert "not found" in str(exc.value)


def test_render_nonzero_exit_raises_d2error(monkeypatch, tmp_path):
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        return _FakeCompleted(returncode=1, stderr=b"boom")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(D2Error) as exc:
        render.render_d2(b"x", "svg", {}, str(tmp_path))
    assert "boom" in str(exc.value)


def test_render_timeout_raises_d2error(monkeypatch, tmp_path):
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        raise subprocess.TimeoutExpired(cmd=argv, timeout=1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(D2Error) as exc:
        render.render_d2(b"x", "svg", {}, str(tmp_path), timeout=1)
    assert "timed out" in str(exc.value)


def test_render_directory_output_is_failure(monkeypatch, tmp_path):
    # Multi-board SVG that d2 turns into a DIRECTORY == failure to adapt.
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        out_path = argv[-1]
        os.remove(out_path)  # remove the pre-made temp file
        os.makedirs(out_path)  # d2 made a directory instead
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(D2Error) as exc:
        render.render_d2(b"layers: {}", "svg", {}, str(tmp_path))
    assert "directory" in str(exc.value)


def test_render_empty_output_is_failure(monkeypatch, tmp_path):
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        # Leaves the temp file empty.
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(D2Error) as exc:
        render.render_d2(b"x", "svg", {}, str(tmp_path))
    assert "no output" in str(exc.value)


def test_render_post_process_applied(monkeypatch, tmp_path):
    _patch_version(monkeypatch)

    def fake_run(argv, **kwargs):
        with open(argv[-1], "w", encoding="utf-8") as handle:
            handle.write('<a href="x">link</a>')
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)

    def add_marker(text):
        return text.replace("<a ", '<a data-marked="1" ')

    name = render.render_d2(
        b"x", "svg", {}, str(tmp_path), post_process=add_marker
    )
    content = open(os.path.join(str(tmp_path), name), encoding="utf-8").read()
    assert 'data-marked="1"' in content


def test_render_pdf_with_animate_interval_drops_flag(monkeypatch, tmp_path):
    # A diagram carrying animate_interval must render to PDF without error: the
    # gate in build_argv drops --animate-interval for the static PDF format
    # (d2 v0.9.0 would otherwise error on it).
    _patch_version(monkeypatch)
    seen = {"argv": None}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        with open(argv[-1], "wb") as handle:
            handle.write(b"%PDF-1.5 fake")
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    name = render.render_d2(
        b"layers: {}", "pdf", {"animate_interval": 500}, str(tmp_path)
    )
    assert name.endswith(".pdf")
    assert not any(
        a.startswith("--animate-interval") for a in seen["argv"]
    )


def test_render_svg_with_animate_interval_keeps_flag(monkeypatch, tmp_path):
    _patch_version(monkeypatch)
    seen = {"argv": None}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        with open(argv[-1], "w", encoding="utf-8") as handle:
            handle.write("<svg/>")
        return _FakeCompleted(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    render.render_d2(b"layers: {}", "svg", {"animate_interval": 500}, str(tmp_path))
    assert "--animate-interval=500" in seen["argv"]
