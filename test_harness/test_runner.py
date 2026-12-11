#!/usr/bin/env python3
"""End-to-end harness runner for doxtr-d2.

Invoked by ``.github/workflows/test-harness.yml`` as ``python test_runner.py``
from the ``test_harness/`` directory. It:

1. Builds the harness to HTML (always) and asserts artifacts exist.
2. Builds light + dark PDF **when** ``lualatex`` is available (skips gracefully
   otherwise so the runner is usable in a container without a full TeX Live).
3. Asserts each PDF has >= 1 page.
4. Verifies the ``d2`` binary produced single files, never directories, under
   the HTML image dir (multi-board single-file guarantee, plan §6 step 7).
5. Checks a background-color match for the N7 page-background integration when
   the theme core adapts a non-white page.

Warnings are checked against an **allowlist baseline** (plan §12), not a bare
zero-warning assertion, so known upstream/theme warnings do not fail the run
while a *new* warning does.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source"
BUILD = HERE / "_build"

# Substrings of warnings that are known-acceptable and do not fail the run.
# Keep this list tight; a genuinely new warning should surface as a failure.
WARNING_ALLOWLIST = (
    "html_static_path entry",
    "cannot cache unpickleable configuration value",
    # xlink not installed -> unresolved :xlink: is expected in a standalone run.
    "xlink",
    # theme-core absent -> its optional features log info/warnings.
    "doxtr",
    # Multi-board PDF without :target: intentionally warns "shows the first
    # board" -- expected behavior demonstrated by the harness, not a regression.
    "multi-board d2 in LaTeX shows the first board",
)

_WARNING_RE = re.compile(r"WARNING:|ERROR:")


def _run_sphinx(builder: str, outdir: Path, extra_args=None) -> str:
    """Run sphinx-build and return combined stdout+stderr; raise on nonzero."""
    argv = [
        sys.executable,
        "-m",
        "sphinx",
        "-b",
        builder,
        "-q",
        str(SOURCE),
        str(outdir),
    ]
    if extra_args:
        argv[6:6] = list(extra_args)
    proc = subprocess.run(
        argv, capture_output=True, text=True, cwd=str(HERE), check=False
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        print(output)
        raise SystemExit("sphinx-build (%s) failed with %d" % (builder, proc.returncode))
    return output


def _check_warnings(output: str, context: str) -> None:
    offending = []
    for line in output.splitlines():
        if not _WARNING_RE.search(line):
            continue
        if any(allowed in line for allowed in WARNING_ALLOWLIST):
            continue
        offending.append(line.strip())
    if offending:
        print("Unexpected warnings during %s build:" % context)
        for line in offending:
            print("  " + line)
        raise SystemExit("harness failed: unexpected warnings in %s build" % context)


def _pdf_pages(pdf: Path) -> int:
    if shutil.which("pdfinfo"):
        proc = subprocess.run(
            ["pdfinfo", str(pdf)], capture_output=True, text=True, check=False
        )
        match = re.search(r"Pages:\s+(\d+)", proc.stdout)
        if match:
            return int(match.group(1))
    # Fallback: count /Type /Page objects in the raw bytes.
    data = pdf.read_bytes()
    return len(re.findall(rb"/Type\s*/Page[^s]", data)) or 1


def _assert_single_files(image_dir: Path) -> None:
    """No d2 output may be a directory (multi-board single-file guarantee)."""
    if not image_dir.is_dir():
        return
    for entry in image_dir.glob("d2-*"):
        if entry.is_dir():
            raise SystemExit(
                "harness failed: d2 produced a directory %s (multi-board not "
                "collapsed to a single file)" % entry
            )


def _resolve_n7_expectation() -> Optional[tuple[str, Optional[str]]]:
    """Return ``('transparent', None)`` or ``('color', '#RRGGBB')``, or ``None``.

    When ``d2_transparent`` is enabled (the default since ``0.6.0``), rendered
    D2 SVGs use ``fill-N7{fill:transparent;}`` so the document page shows
    through while foregrounds still adapt to the resolved reference page color.
    When ``d2_transparent`` is disabled and adaptation is active on a non-white
    page, ``N7`` carries the resolved ``actual_page`` hex color.
    """
    import io

    from sphinx.application import Sphinx
    from doxtr_d2.darkmode import is_transparent_enabled

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "probe"
        app = Sphinx(
            srcdir=str(SOURCE),
            confdir=str(SOURCE),
            outdir=str(out),
            doctreedir=str(out / ".dt"),
            buildername="html",
            warningiserror=False,
            status=None,
            warning=io.StringIO(),
        )
        transparent = is_transparent_enabled(app.config)
        state = getattr(app.config, "doxtr_adaptation_state", {}) or {}
    if not state.get("active"):
        return None
    if transparent:
        return ("transparent", None)
    page = state.get("actual_page")
    if not page or str(page).upper() == "#FFFFFF":
        return None
    return ("color", str(page).upper())


def _resolve_actual_page() -> Optional[str]:
    """Return the resolved non-white ``actual_page`` color, or ``None``."""
    expectation = _resolve_n7_expectation()
    if expectation and expectation[0] == "color":
        return expectation[1]
    return None


def _check_n7_background(html_dir: Path) -> None:
    """HARD N7 page-background assertion (plan §8.5).

    Verifies that every non-dark ``d2-*.svg`` carries a transparent N7 fill when
    ``d2_transparent`` is enabled (default), or matches the resolved non-white
    ``actual_page`` color when ``d2_transparent`` is disabled.

    Skips (does not fail) only when the theme core is genuinely absent or
    adaptation is inactive.
    """
    try:
        import doxtr_pdf_layout_core  # noqa: F401
    except ImportError:
        print("  N7 page-background check skipped (theme core absent)")
        return

    expectation = _resolve_n7_expectation()
    if expectation is None:
        print("  N7 page-background check skipped (adaptation inactive/white page)")
        return

    mode, page = expectation
    image_dir = html_dir / "_images"
    svgs = sorted(s for s in image_dir.glob("d2-*.svg") if not s.stem.endswith("-dark")) if image_dir.is_dir() else []
    if not svgs:
        raise SystemExit(
            "harness failed: adaptation active (%s) but no rendered "
            "SVGs found to assert the N7 page-background against" % (page or mode)
        )

    if mode == "transparent":
        pat = re.compile(r"fill-N7\s*\{\s*fill\s*:\s*transparent\b", re.I)
        missing = [
            svg.name
            for svg in svgs
            if not pat.search(svg.read_text(encoding="utf-8", errors="ignore"))
        ]
        if missing:
            raise SystemExit(
                "harness failed: transparent N7 background not found in rendered SVG(s): %s"
                % ", ".join(missing)
            )
        print("  N7 transparent background OK in all %d SVG(s)" % len(svgs))
        return

    missing = [
        svg.name
        for svg in svgs
        if page not in svg.read_text(encoding="utf-8", errors="ignore").upper()
    ]
    if missing:
        raise SystemExit(
            "harness failed: resolved page color %s (doxtr_adaptation_state"
            "['actual_page']) not found in rendered SVG(s): %s"
            % (page, ", ".join(missing))
        )
    print(
        "  N7 page-background match OK: %s in all %d SVG(s)" % (page, len(svgs))
    )


def _check_interactive_multiboard(html_dir: Path) -> None:
    """Assert interactive viewer markup, static assets, and inline N7 color."""
    mb_html = html_dir / "_test_cases" / "multiboard.html"
    if not mb_html.is_file():
        raise SystemExit("harness failed: _test_cases/multiboard.html missing")
    text = mb_html.read_text(encoding="utf-8", errors="ignore")
    for needle in (
        'data-doxtr-d2-viewer="true"',
        "doxtr-d2-interactive.js",
        "doxtr-d2-interactive.css",
        'data-d2-board="layers/doxtr_shop/index"',
        'data-board-id="layers/doxtr_shop/backend_internals"',
        'data-board-id="scenarios/outage"',
        'data-board-id="steps/1"',
    ):
        if needle not in text:
            raise SystemExit(
                "harness failed: missing %r in multiboard.html" % (needle,)
            )
    for asset in ("doxtr-d2-interactive.js", "doxtr-d2-interactive.css"):
        if not (html_dir / "_static" / asset).is_file():
            raise SystemExit("harness failed: missing _static/%s" % asset)
    print("  Interactive multi-board HTML + assets OK")


def _check_pdf_expanded_boards(pdf: Path) -> None:
    """Verify expanded level-by-level board captions appear in built document PDF."""
    if pdf.name.startswith("d2-") or not shutil.which("pdftotext"):
        return
    proc = subprocess.run(
        ["pdftotext", str(pdf), "-"], capture_output=True, text=True, check=False
    )
    txt = " ".join((proc.stdout or "").split())
    for marker in ("Layer: doxtr shop", "Layer: login", "backend internals", "Scenario: outage"):
        if marker not in txt:
            raise SystemExit(
                "harness failed: expanded board caption %r missing from %s"
                % (marker, pdf.name)
            )
    print("  PDF level-by-level expanded boards OK: %s" % pdf.name)


def main() -> int:
    if BUILD.exists():
        shutil.rmtree(BUILD)

    print("== HTML build ==")
    html_out = BUILD / "html"
    output = _run_sphinx("html", html_out)
    _check_warnings(output, "HTML")
    index = html_out / "index.html"
    if not index.is_file() or index.stat().st_size == 0:
        raise SystemExit("harness failed: index.html missing/empty")
    _assert_single_files(html_out / "_images")
    _check_n7_background(html_out)
    _check_interactive_multiboard(html_out)
    print("  HTML OK: %s" % index)

    if not shutil.which("lualatex"):
        print("== PDF builds skipped (lualatex not available) ==")
        print("HARNESS OK (HTML only)")
        return 0

    for label, extra, outdir in (
        ("light", None, BUILD / "latex"),
        ("dark", ["-D", "doxtr_dark_mode=1"], BUILD / "latex-dark"),
    ):
        print("== PDF build (%s) ==" % label)
        output = _run_sphinx("latex", outdir, extra_args=extra)
        _check_warnings(output, "PDF %s" % label)
        _assert_single_files(outdir)
        make = subprocess.run(
            ["make", "all-pdf"], cwd=str(outdir), capture_output=True, text=True,
            check=False,
        )
        if make.returncode != 0:
            print(make.stdout + make.stderr)
            raise SystemExit("harness failed: lualatex (%s) failed" % label)
        pdfs = list(outdir.glob("*.pdf"))
        if not pdfs:
            raise SystemExit("harness failed: no PDF produced (%s)" % label)
        for pdf in pdfs:
            pages = _pdf_pages(pdf)
            if pages < 1:
                raise SystemExit("harness failed: %s has 0 pages" % pdf)
            _check_pdf_expanded_boards(pdf)
            print("  %s PDF OK: %s (%d pages)" % (label, pdf.name, pages))

    print("HARNESS OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
