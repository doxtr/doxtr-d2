# Minimal Sphinx configuration for the doxtr-d2 test harness.
#
# This exercises the extension end-to-end: inline + file diagrams, captions,
# links (:ref: / :xlink: / custom scheme), multi-board, sketch, layouts, and --
# when doxtr-pdf-theme-core is installed -- the dark palette integration and the
# _dark file swap. The harness runner (test_runner.py) builds this to HTML and,
# where lualatex is available, to light + dark PDF.

project = "doxtr-d2 harness"
author = "Doxtr"
version = "0.1.0"
release = "0.1.0"

master_doc = "index"
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

extensions = ["doxtr_d2"]

# sphinxcontrib-xlink is optional; enable it (and a sample link map) only when it
# is importable so the harness runs standalone too.
try:
    import sphinxcontrib.xlink  # noqa: F401

    extensions.append("sphinxcontrib.xlink")
    xlink = {
        "d2-home": ("https://d2lang.com/", "d2 language"),
    }
except ImportError:
    pass

# doxtr-pdf-theme-core is optional and is a *PDF/LaTeX* theme + inline
# generators (not an HTML theme). Loading it as an extension is what lights up
# the dark-palette integration on the LaTeX path; we do NOT set html_theme from
# it. Register it as an extension when importable so config values exist.
try:
    import doxtr_pdf_theme_core  # noqa: F401

    if hasattr(doxtr_pdf_theme_core, "setup"):
        extensions.append("doxtr_pdf_theme_core")
except ImportError:
    pass

# A stable light background so the N7 page-background match has something to
# assert against (see test_runner.py). Explicitly force adaptation on so the
# core resolves doxtr_adaptation_state['actual_page'] deterministically (the
# 'auto' default would also activate for this non-white page, but the harness
# hard-asserts the N7 match, so we pin it). Only takes effect when the core is
# installed.
doxtr_semantic_palette = {"page": "#F5F0E8"}
try:
    import doxtr_pdf_theme_core  # noqa: F401

    doxtr_adapt_colors_to_page = True
except ImportError:
    pass

# Deterministic renders for the harness.
d2_pad = 40
