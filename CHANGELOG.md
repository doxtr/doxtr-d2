# Changelog

All notable changes to **doxtr-d2** are documented here. The format is loosely
based on [Keep a Changelog](https://keepachangelog.com/), and the project
adheres to [Semantic Versioning](https://semver.org/).

## [0.5.0] — 2026-12-03

### Added

- **Interactive HTML multi-board viewer (new default: `d2_multiboard_svg = "interactive"`).**
  Multi-board D2 compositions (`layers`, `scenarios`, `steps`, including nested
  layers and empty-root diagrams) now compile into a self-contained inline
  HTML/SVG drill-down widget with zero external JS dependencies:
  - Click linked shapes directly in the SVG (e.g. `link: layers.doxtr_shop`)
    to drill down in-place without opening tabs or generating PDFs.
  - Automatic toolbar with **Back**, **Up**, clickable **Breadcrumbs**,
    **Layers** quick-drill pills, **Scenarios** selector tabs, and **Steps**
    `Prev`/`Next` stepper + keyboard shortcuts (`Esc`, `ArrowLeft`/`ArrowRight`).
  - Native light/dark theme switching (`build_interactive_html_injection` +
    `adapt_svg_dark_media`) wired to `doxtr-html-theme-core`
    (`data-color-scheme`) and OS `prefers-color-scheme`, keeping the currently
    open board intact across theme switches.
- **Level-by-level static expansion for non-HTML formats (`d2_multiboard_static = "expand"`, default).**
  New `static_expand` `SphinxPostTransform` expands multi-board diagrams into
  sequential sibling figures ordered breadth-first (Overview → Level 1 → Level 2
  → …) across LaTeX/PDF (`\sphinxincludegraphics[page=k,...]`), EPUB (with
  paired `-dark.svg` variants and zero JavaScript), Confluence (flat per-board
  PNG attachments), Texinfo, and `text`/`man` placeholders.
- **Per-directive `:multiboard:` option** (`interactive`/`animate`/`root`/`expand`/`error`).
- **New `doxtr_d2.boards` and `doxtr_d2.interactive` modules**, plus static
  frontend assets `doxtr-d2-interactive.js` / `doxtr-d2-interactive.css`
  (loaded exclusively on HTML-family builders).
- **`render_d2_multiboard` & `render_multiboard_backend` seam** caching board
  trees outside `_images/` under `doctreedir/d2-multiboard-cache`.

### Changed

- Default `d2_multiboard_svg` changed from `"animate"` to `"interactive"`
  (`:animate_interval:` > 0 and explicit `:target:` continue to override it).
- Multi-board PDF diagrams without `:target:` now expand all boards in
  level-by-level BFS order instead of emitting only page 1 with a warning
  (restore previous behavior via `d2_multiboard_static = "root"`).

## [0.4.1] — 2026-12-02

### Fixed

- **Apple Books / EPUB `auto` dark-mode `-dark` diagram emission.** Emit dual
  light and dark D2 diagram assets during EPUB builds so Apple Books and dark
  EPUB readers render the dark variant automatically.

## [0.4.0] — 2026-11-30

### Added

- **Universal `doxtr-theme-core` integration.** `doxtr_d2.darkmode` now integrates
  with `doxtr-theme-core` alongside `doxtr-pdf-theme-core` so shared brand
  semantic palettes and dark-mode resolution apply across HTML, PDF, and EPUB
  themes.
- **Confluence builder support & Python >=3.10.** Includes `doxtr_d2/confluence.py`
  and drops Python 3.8/3.9 (superseding unreleased `-dev` tag `0.3.0`).

## [0.2.1] — 2026-11-11

### Fixed

- **d2 diagrams are no longer silently dropped from `confluence` builds.** The
  extension emitted a custom `d2node` with per-builder translator visitors for
  `html`, `latex`, `text`, `man` and `texinfo` only, so
  `sphinxcontrib-confluencebuilder` (which has no `d2node` visitor) dropped
  every diagram — even though `formats.py` already declared `confluence → png`.

### Added

- New `doxtr_d2/confluence.py` module registering a `SphinxPostTransform`
  restricted to the `confluence`/`singleconfluence` builders. It runs in the
  resolve phase (before the Confluence asset manager scans the doctree for
  `image` nodes), renders each `d2node` to a raster image under the builder
  image dir, and replaces the node with a real `image` node so the diagram is
  uploaded as a page attachment and referenced from the Confluence storage
  format. Non-embeddable resolved formats fall back to `png`; `svg` is kept
  when explicitly resolved. The registration is import-guarded and a no-op for
  every other builder.

## [0.3.0] — 2026-11-11

### Added

- **Confluence builder support for d2 diagrams.** New `doxtr_d2/confluence.py`
  module registering a `SphinxPostTransform` restricted to the
  `confluence`/`singleconfluence` builders. It runs in the resolve phase
  (before the Confluence asset manager scans the doctree for `image` nodes),
  renders each `d2node` to a raster image under the builder image dir, and
  replaces the node with a real `image` node so the diagram is uploaded as a
  page attachment and referenced from the Confluence storage format.
  Non-embeddable resolved formats fall back to `png`; `svg` is kept when
  explicitly resolved. The registration is import-guarded and a no-op for
  every other builder.

### Fixed

- **d2 diagrams are no longer silently dropped from `confluence` builds.** The
  extension emitted a custom `d2node` with per-builder translator visitors for
  `html`, `latex`, `text`, `man` and `texinfo` only, so
  `sphinxcontrib-confluencebuilder` (which has no `d2node` visitor) dropped
  every diagram — even though `formats.py` already declared `confluence → png`.

### Changed

- **Dropped support for Python 3.8 and 3.9.** The minimum supported version is
  now Python 3.10. `requires-python` is `>=3.10` and the CI test matrix runs on
  3.10, 3.11 and 3.12.
- **Switched the `:xlink:` integration from `sphinxcontrib-xlink` to the
  maintained [`doxtr-xlink`](https://github.com/doxtr/doxtr-xlink).** The
  `[xlink]` extra and the `dev` extra now depend on `doxtr-xlink`. The former
  library is no longer maintained.
- `links.py` now resolves `:xlink:`id`` targets by parsing `doxtr-xlink`'s
  `.xlink` files under `xlink_directory` (relative to the Sphinx source dir),
  replacing the old `config.xlink` mapping. Each entry is `id :: title :: url`
  (an optional 4th `:: tags` field is ignored); the URL is read from the third
  field. Graceful degradation (warn + drop the link, build still succeeds) is
  preserved when `doxtr-xlink` is not installed/configured or the id is unknown.
- Test harness `conf.py` loads the `doxtr_xlink` extension and sets
  `xlink_directory`; the sample `d2-home` id now lives in
  `test_harness/source/xlinks/harness.xlink` (replacing the inline `xlink`
  config map).

### Added

- `[all]` install extra aggregating all runtime optional integrations
  (`theme` + `xlink`): `pip install "doxtr-d2[all]"`.

## [0.1.0] — 2026-10-19

Initial implementation of the d2 Sphinx extension.

### Added

- `.. d2::` reStructuredText directive rendering d2 diagrams via the external
  `d2` binary (inline script **or** a `.d2` file argument, mutually exclusive).
- Per-builder output-format resolution (`formats.py`) with a built-in
  builder→format map and a `d2_builder_formats` override; `d2_default_format`
  fallback for unlisted builders.
- Render pipeline (`render.py`): `shell=False` subprocess invocation, a
  content-addressed cache keyed on the post-injection stdin payload plus the
  `d2 --version`, and atomic temp-file + `os.replace` writes (justifying
  `parallel_write_safe`).
- Builder visitors for `html`/`epub` (svg `<object>` / raster `<img>`), `latex`
  (width-capped `\sphinxincludegraphics` PDF), `text`/`man` (placeholder), and a
  best-effort `texinfo` raster path.
- Soft `doxtr-pdf-theme-core` integration (`darkmode.py`): the binding is
  guarded on `ImportError` only, with a per-symbol capability map so version
  skew warns instead of silently degrading. Includes the pure, total
  `build_theme_overrides()` d2-slot mapping (monotonic `N1`→`N7` neutral ramp,
  palette-derived accents, WCAG contrast guard on label slots), the
  `build_injection()` fallback chain wired into the visitors (custom palette
  overrides → base `d2_dark_theme`/`200` → light `d2_theme`), LaTeX-gated dark
  injection (`d2_dark_html` opt-in for HTML), the light-mode `N7`
  page-background match, `_dark` file-swap registration (with the required
  `.d2` swap-extension append), and the `mark_image_dark_ready` no-op hook.
- Link handling (`links.py`): full `:ref:`/`:doc:`/domain-role resolution to
  builder-relative URIs (dropped on the PDF path), `:xlink:` resolution with
  graceful degradation when `doxtr-xlink` is absent, scheme-agnostic
  raw/custom-scheme passthrough, and an allowlist/denylist scheme policy
  (`javascript`/`data`/`vbscript` stripped by default). Honors the mp-inherited
  own-line `link:` constraint and adds SVG `target="_blank"` post-processing.
- Multi-board handling (`formats.py`): detection of `layers`/`scenarios`/`steps`
  compositions and single-file adaptation per format — animated/`root`/`error`
  SVG policy (`d2_multiboard_svg`), multipage PDF (page 1 in LaTeX, `:target:`
  to select a board), animated GIF; a d2-created directory is treated as a
  failure to adapt.
- Full `d2_*` configuration surface with correct types (theme ids typed
  `[int]`, not `[bool]`).
- Renderer replacement seam: `doxtr_d2.render.render_backend` (defaulting to
  `render_d2`) is the single indirection the visitors call through, so a child
  theme can replace all rendering by reassigning one value instead of overriding
  every visitor.
- Per-directive `:format:` validation against the active builder in the visitor
  path: an unembeddable format (e.g. `pdf`/`gif` on an HTML builder) warns and
  falls back to a safe format (raises under `d2_strict`).
- Layout-engine validation (`d2_extra_layouts`): a resolved engine outside
  `{dagre, elk} ∪ d2_extra_layouts` warns and falls back to the default engine
  (raises under `d2_strict`).
- Multi-board SVG `:target:` precedence fix: under the default
  `d2_multiboard_svg="animate"` policy an explicit `:target:` is now honored
  **before** auto-animate (an explicit `animate_interval` still wins over
  `:target:`).
- Unit tests (`tests/`): directive parsing, per-builder + multi-board format
  resolution, cache-key/argv/subprocess handling (monkeypatched), link
  rewriting, dark theme-overrides + fallback chain, and build-based visitor
  integration tests (skipped when `d2` is absent). Coverage ≥ the 75% floor.
- End-to-end harness (`test_harness/`) with a `test_runner.py` that builds HTML
  and (when `lualatex` is present) light/dark PDF, asserts artifacts and PDF
  page counts, enforces the multi-board single-file guarantee, and checks the
  `N7` page-background match against a warnings allowlist baseline.
- `README.md` documenting install, usage, all directive options and `d2_*`
  config values, the per-builder format table, the per-builder `:format:`
  validation behavior, the layout-engine validation, the renderer replacement
  seam, dark-mode/theme-core behavior, the links section (ref/xlink/custom
  schemes + own-line constraint), the multi-board notes, and the LuaLaTeX
  requirement.

### Fixed

- `--animate-interval` on non-animation formats: `build_argv` now only emits
  `--animate-interval=<n>` for animation-capable formats (`svg`/`gif`), gated on
  the output format threaded in from `render_d2`. d2 v0.9.0 errors on the flag
  for static formats, so a diagram carrying `:animate_interval:` (or a global
  `d2_animate_interval > 0`) previously broke the LaTeX/PDF build; it now renders
  cleanly to PDF/PNG with the flag dropped (the PDF shows the first board, the
  documented multi-board PDF behavior). The `doxtr-d2` chapter's animate example
  no longer needs the `.. only:: html` guard.

### Changed

- Narrowed broad `except` clauses to precise exception tuples: `links.py`'s
  `get_relative_uri` guard catches `(NoUri, KeyError, ValueError)`; the
  `darkmode.py` core-helper guards catch `(ImportError, AttributeError,
  TypeError)` and log at debug rather than silently passing; the strict-mode
  visitor test asserts `(SphinxError, D2Error)`.
- Harness `_check_n7_background` is now a **hard assertion**: it reads the
  resolved page color from `doxtr_adaptation_state['actual_page']` and requires
  an exact match in every rendered SVG, skipping only when the theme core is
  absent or adaptation is inactive.
- CI (`test.yml`) installs the pinned `d2` v0.9.0 binary so the build-based
  visitor tests run and `nodes.py` coverage stays above the 75% gate.

### Notes

- **Theme-core dependency floor is `>=1.1.9`, not the plan's tentative
  `>=1.1.10`.** The plan set `>=1.1.10` conditionally ("unless an earlier
  release is verified to export them"). All four required integration APIs
  (`get_dark_mode_context`, `is_dark_mode_active`, `register_dark_swap_directive`,
  `mark_image_dark_ready`) are exported by and verified against `1.1.9`, which is
  the earliest release confirmed to export the full set — so the floor is set to
  `>=1.1.9` in `pyproject.toml` and the CI workflows.
