# doxtr-d2 Test Harness

An end-to-end Sphinx project that exercises the `doxtr-d2` extension. It renders
inline and file-based diagrams, captions, links (`:ref:` / `:xlink:` /
custom-scheme), multi-board compositions, sketch/layout styling, and -- when
[`doxtr-pdf-layout-core`](https://github.com/doxtr/doxtr-pdf-layout-core) is
installed -- the dark palette integration and `_dark` file swap.

## Running

```bash
# From this directory:
python test_runner.py
```

The runner:

1. Builds the harness to **HTML** and asserts `index.html` exists.
2. Builds **light + dark PDF** when `lualatex` is available (skips gracefully
   otherwise).
3. Asserts each PDF has at least one page.
4. Verifies no d2 output is a directory (multi-board single-file guarantee).
5. Checks the N7 page-background match when the theme core adapts a non-white
   page.

Warnings are checked against an allowlist baseline (see `WARNING_ALLOWLIST` in
`test_runner.py`), not a bare zero-warning assertion.

## Make targets

```bash
make html            # HTML only
make latexpdf        # light-mode PDF
make latexpdf-dark   # dark-mode PDF (-D doxtr_dark_mode=1)
make clean
```
