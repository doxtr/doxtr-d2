"""The d2 render pipeline: subprocess invocation, caching, atomic writes.

This module is the *only* place that shells out to the ``d2`` binary. The
builder visitors (``nodes.py``) never construct argv or call subprocess
directly -- they call :func:`render_d2`. That boundary is what lets a child
theme swap in an entirely different renderer (a d2 HTTP service, a different
diagram tool) without touching the directive or the visitors.

Pipeline (plan §6):

1. The caller supplies the *final* stdin bytes (inline/file script, already
   link-rewritten and dark-theme-injected).
2. A cache key is ``md5(stdin + resolved_options + format + d2_version)``.
   Hashing the post-injection payload makes the key exact by construction;
   including the d2 version prevents stale artifacts surviving an upgrade.
3. Output path is ``d2-<hash>.<ext>`` under the builder image dir; existing
   single-file outputs are reused (skip re-render).
4. argv is built with ``shell=False`` (list form, never string interpolation);
   ``--scale`` only when ``> 0``; ``--timeout`` wired to both the flag and the
   subprocess timeout.
5. d2 renders to a temp file in the image dir, then ``os.replace()`` atomically
   moves it into place -- this is what justifies ``parallel_write_safe``.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import posixpath
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .errors import D2Error

# Cache of ``d2 --version`` output, keyed by binary path, queried once per
# process. Part of the cache key so upgrading d2 invalidates stale artifacts.
_D2_VERSION_CACHE: Dict[str, str] = {}

# Extra seconds granted to the subprocess timeout over the d2 ``--timeout`` so a
# clean d2 timeout (which exits with an error) is preferred over a hard kill.
_SUBPROCESS_TIMEOUT_MARGIN = 10


def get_d2_version(binary: str) -> str:
    """Return ``d2 --version`` output for *binary*, cached per process.

    On any failure returns ``"unknown"`` rather than raising -- the version only
    feeds the cache key, so a missing binary is surfaced later by the render
    call itself with a clearer error.
    """
    if binary in _D2_VERSION_CACHE:
        return _D2_VERSION_CACHE[binary]
    try:
        result = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        version = (result.stdout or result.stderr or "").strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        version = "unknown"
    _D2_VERSION_CACHE[binary] = version
    return version


def compute_cache_key(
    stdin_bytes: bytes,
    resolved_options: Mapping[str, Any],
    fmt: str,
    d2_version: str,
) -> str:
    """Compute the deterministic cache key for a render (plan §6.3)."""
    # Non-cryptographic use (content-addressed cache key); disable the FIPS
    # "security" flag so this does not raise on FIPS-restricted hosts.
    try:
        hasher = hashlib.md5(usedforsecurity=False)  # type: ignore[call-arg]
    except TypeError:  # Python < 3.9 has no usedforsecurity kwarg
        hasher = hashlib.md5()
    hasher.update(stdin_bytes)
    hasher.update(
        json.dumps(dict(resolved_options), sort_keys=True, default=str).encode("utf-8")
    )
    hasher.update(fmt.encode("utf-8"))
    hasher.update(d2_version.encode("utf-8"))
    return hasher.hexdigest()


# Formats for which d2 accepts ``--animate-interval``. d2 v0.9.0 errors on the
# flag for static formats (``pdf``/``png``); only animation-capable outputs
# (``svg``/``gif``) may carry it. The flag is meaningless for static output.
ANIMATE_CAPABLE_FORMATS = frozenset({"svg", "gif"})


def build_argv(
    binary: str,
    output_path: str,
    resolved_options: Mapping[str, Any],
    fonts: Optional[Mapping[str, str]] = None,
    timeout: int = 120,
    fmt: Optional[str] = None,
    *,
    no_xml_tag: bool = False,
    salt: Optional[str] = None,
) -> List[str]:
    """Build the d2 argv (list form; ``shell=False``).

    Reads flags from *resolved_options* (already merged directive+config). Only
    emits a flag when the option has a meaningful value; notably ``--scale`` is
    appended **only when > 0** (d2's ``-1`` default means auto).

    ``--animate-interval`` is emitted **only** when *fmt* is an
    animation-capable format (:data:`ANIMATE_CAPABLE_FORMATS`, i.e. ``svg`` /
    ``gif``). d2 v0.9.0 errors on the flag for static formats (``pdf``/``png``),
    where it is meaningless, so a diagram carrying ``animate_interval`` renders
    cleanly to PDF/PNG with the flag simply dropped (never raised). When *fmt*
    is ``None`` (format unknown) the flag is treated conservatively as if the
    format were animation-capable, preserving the pre-gate behaviour for callers
    that do not thread the format.

    Input is ``-`` (stdin); output is the absolute *output_path* (d2 picks the
    format from the extension).
    """
    argv: List[str] = [binary]

    # TODO(extensibility): the per-flag blocks below could be driven by a
    # declarative spec (``[(option_key, flag, emit_predicate, formatter), ...]``)
    # so a child theme can add a d2 flag without editing this function. Kept
    # explicit for now to avoid churn in the heavily-tested argv path (item 9).
    theme = resolved_options.get("theme")
    if theme is not None:
        argv.append("--theme=%d" % int(theme))

    layout = resolved_options.get("layout")
    if layout:
        argv.append("--layout=%s" % layout)

    pad = resolved_options.get("pad")
    if pad is not None:
        argv.append("--pad=%d" % int(pad))

    if resolved_options.get("sketch"):
        argv.append("--sketch")

    if resolved_options.get("center"):
        argv.append("--center")

    scale = resolved_options.get("scale")
    if scale is not None and float(scale) > 0:
        argv.append("--scale=%s" % scale)

    animate = resolved_options.get("animate_interval")
    if animate and (fmt is None or fmt in ANIMATE_CAPABLE_FORMATS):
        argv.append("--animate-interval=%d" % int(animate))

    target = resolved_options.get("target")
    if target is not None:
        argv.append("--target=%s" % target)

    if no_xml_tag or resolved_options.get("no_xml_tag"):
        argv.append("--no-xml-tag")

    eff_salt = salt if salt is not None else resolved_options.get("salt")
    if eff_salt:
        argv.append("--salt=%s" % eff_salt)

    for key, flag in (
        ("regular", "--font-regular"),
        ("italic", "--font-italic"),
        ("bold", "--font-bold"),
        ("semibold", "--font-semibold"),
        ("mono", "--font-mono"),
        ("mono-bold", "--font-mono-bold"),
        ("mono-italic", "--font-mono-italic"),
        ("mono-semibold", "--font-mono-semibold"),
    ):
        path = (fonts or {}).get(key)
        if path:
            argv.append("%s=%s" % (flag, path))

    argv.append("--timeout=%d" % int(timeout))
    argv.append("-")  # read script from stdin
    argv.append(output_path)  # write by extension
    return argv


def _make_png_edge_transparent(png_path: str, tolerance: int = 6) -> None:
    """Flood-fill exterior border pixels matching corner background to alpha 0.

    ``d2`` v0.9.0 ignores ``N7: transparent`` when exporting PNGs and writes an
    opaque RGB image. Flood-filling only from image edges preserves interior
    white boxes and shapes while making the canvas background transparent.
    """
    try:
        from collections import deque
        from PIL import Image
    except ImportError:
        return

    with Image.open(png_path) as raw:
        im = raw.convert("RGBA")
        w, h = im.size
        if w <= 0 or h <= 0:
            return
        px = im.load()
        if px is None:
            return

        # Skip if already transparent along corners.
        corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
        if any(c[3] == 0 for c in corners):
            return

        bg = corners[0]
        if max(bg[0], bg[1], bg[2]) < 245:
            # Dark or explicitly colored solid canvas: do not key out corners
            return

        def _matches_bg(rgba: Tuple[int, int, int, int]) -> bool:
            return (
                abs(rgba[0] - bg[0]) <= tolerance
                and abs(rgba[1] - bg[1]) <= tolerance
                and abs(rgba[2] - bg[2]) <= tolerance
            )

        visited = bytearray(w * h)
        q: deque[Tuple[int, int]] = deque()
        for x in range(w):
            for y in (0, h - 1):
                idx = y * w + x
                if not visited[idx] and _matches_bg(px[x, y]):
                    visited[idx] = 1
                    q.append((x, y))
        for y in range(1, h - 1):
            for x in (0, w - 1):
                idx = y * w + x
                if not visited[idx] and _matches_bg(px[x, y]):
                    visited[idx] = 1
                    q.append((x, y))

        while q:
            cx, cy = q.popleft()
            r, g, b, _ = px[cx, cy]
            px[cx, cy] = (r, g, b, 0)
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    nidx = ny * w + nx
                    if not visited[nidx] and _matches_bg(px[nx, ny]):
                        visited[nidx] = 1
                        q.append((nx, ny))

        im.save(png_path, format="PNG")


def render_d2(
    stdin_bytes: bytes,
    fmt: str,
    resolved_options: Mapping[str, Any],
    image_dir: str,
    *,
    binary: str = "d2",
    fonts: Optional[Mapping[str, str]] = None,
    timeout: int = 120,
    cwd: Optional[str] = None,
    post_process: Optional[Callable[[str], str]] = None,
    transparent: bool = False,
) -> str:
    """Render *stdin_bytes* to a cached ``d2-<hash>.<ext>`` file.

    Args:
        stdin_bytes: the exact bytes to send to d2's stdin (post-injection).
        fmt: output format (``svg``/``png``/``pdf``/``gif``).
        resolved_options: merged directive+config options (also feeds the key).
        image_dir: absolute builder image dir; output + temp files live here.
        binary: the d2 binary (argv[0]); ``shell=False``.
        fonts: optional ``{role: ttf-path}`` map.
        timeout: d2 ``--timeout`` seconds (also caps the subprocess).
        cwd: working dir for the subprocess (script dir, for relative includes).
        post_process: optional ``str -> str`` transform applied to the rendered
            *text* output (e.g. SVG link rewriting) on the temp file before the
            atomic replace. Only meaningful for text formats (svg).

    Returns:
        The output filename **relative to** *image_dir* (e.g. ``d2-abcd.svg``).

    Raises:
        D2Error: on missing binary, non-zero exit, or timeout. The visitor turns
            this into a warning + skip unless ``d2_strict``.
    """
    os.makedirs(image_dir, exist_ok=True)

    d2_version = get_d2_version(binary)
    key_fmt = "%s-transparent" % fmt if (transparent and fmt == "png") else fmt
    cache_key = compute_cache_key(stdin_bytes, resolved_options, key_fmt, d2_version)
    out_name = "d2-%s.%s" % (cache_key, fmt)
    out_path = os.path.join(image_dir, out_name)

    # Reuse an existing single-file output (multi-board directory cases are
    # handled by the caller choosing a single-file representation first).
    if os.path.isfile(out_path):
        return out_name

    # Render to a temp file in the image dir, then os.replace() into place.
    tmp_fd, tmp_path = tempfile.mkstemp(
        prefix="d2-tmp-", suffix="." + fmt, dir=image_dir
    )
    os.close(tmp_fd)

    # Build argv with the real temp output path (no placeholder mutation).
    argv = build_argv(
        binary,
        output_path=tmp_path,
        resolved_options=resolved_options,
        fonts=fonts,
        timeout=timeout,
        fmt=fmt,
    )

    _invoke_d2(
        argv,
        stdin_bytes,
        binary=binary,
        cwd=cwd,
        timeout=timeout,
        cleanup_path=tmp_path,
    )

    # d2 may create a directory for multi-board SVG; that means the caller failed
    # to pick a single-file representation. Treat it as an error (plan §6.7).
    if os.path.isdir(tmp_path):
        _cleanup(tmp_path)
        raise D2Error(
            "d2 produced a directory (multi-board without a single-file "
            "representation); set :target: or an animate interval"
        )

    if not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
        _cleanup(tmp_path)
        raise D2Error("d2 produced no output for format %r" % (fmt,))

    # Post-process the rendered text (e.g. SVG link target="_blank") on the temp
    # file, before the atomic replace, so the final path is never mutated in
    # place (parallel-write safety, plan §6 step 8).
    if post_process is not None:
        try:
            with open(tmp_path, "r", encoding="utf-8") as handle:
                text = handle.read()
            transformed = post_process(text)
            if transformed != text:
                with open(tmp_path, "w", encoding="utf-8") as handle:
                    handle.write(transformed)
        except (OSError, UnicodeError) as exc:
            _cleanup(tmp_path)
            raise D2Error("d2 output post-processing failed: %s" % (exc,)) from exc

    if fmt == "png" and transparent:
        _make_png_edge_transparent(tmp_path)

    os.replace(tmp_path, out_path)
    return out_name


def _collect_dir_files(root_dir: str, fmt: Optional[str] = None) -> Dict[str, str]:
    """Return ``{rel_posix_path: abs_path}`` for rendered board files inside *root_dir*.

    When *fmt* is supplied (e.g. ``"svg"`` or ``"png"``), ignore internal d2
    metadata files such as ``.d2-board-output-manifest-v1.json`` and any other
    files that do not match the requested format extension.
    """
    clean_ext = fmt.lstrip(".").lower() if fmt else ""
    suffix = (".%s" % clean_ext) if clean_ext else ""
    collected: Dict[str, str] = {}
    for walk_root, _, files in os.walk(root_dir):
        for fn in sorted(files):
            if fn.startswith("."):
                continue
            if suffix and not fn.lower().endswith(suffix):
                continue
            abs_p = os.path.join(walk_root, fn)
            rel = os.path.relpath(abs_p, root_dir).replace(os.sep, "/")
            collected[posixpath.normpath(rel)] = abs_p
    return collected


def _invoke_d2(
    argv: List[str],
    stdin_bytes: bytes,
    *,
    binary: str,
    cwd: Optional[str],
    timeout: int,
    cleanup_path: str,
) -> None:
    """Run ``d2`` subprocess and raise :class:`D2Error` on error/timeout."""
    try:
        result = subprocess.run(
            argv,
            input=stdin_bytes,
            cwd=cwd,
            shell=False,
            capture_output=True,
            timeout=timeout + _SUBPROCESS_TIMEOUT_MARGIN,
            check=False,
        )
    except FileNotFoundError as exc:
        _cleanup(cleanup_path)
        raise D2Error(
            "d2 binary %r not found (set the d2_binary config value)" % (binary,)
        ) from exc
    except subprocess.TimeoutExpired as exc:
        _cleanup(cleanup_path)
        raise D2Error("d2 timed out after %ss" % (timeout,)) from exc
    except OSError as exc:
        _cleanup(cleanup_path)
        raise D2Error("failed to invoke d2: %s" % (exc,)) from exc

    if result.returncode != 0:
        stderr = result.stderr or b""
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        _cleanup(cleanup_path)
        raise D2Error(
            "d2 exited with status %d:\n%s" % (result.returncode, stderr.strip())
        )


def render_d2_multiboard(
    stdin_bytes: bytes,
    fmt: str,
    resolved_options: Mapping[str, Any],
    cache_dir: str,
    *,
    binary: str = "d2",
    fonts: Optional[Mapping[str, str]] = None,
    timeout: int = 120,
    cwd: Optional[str] = None,
    transparent: bool = False,
) -> Tuple[str, Dict[str, str]]:
    """Render a multi-board D2 script into a cached directory of per-board files.

    Stores output under ``<cache_dir>/d2-<hash>/`` (never inside the builder's
    ``_images/`` folder) and returns ``(cache_key, {rel_posix_path: abs_path})``.
    Handles both directory output (the normal multi-board D2 behavior) and
    single-file output (e.g. if a heuristic match turned out to be single-board).
    """
    os.makedirs(cache_dir, exist_ok=True)

    d2_version = get_d2_version(binary)
    opts = dict(resolved_options)
    # Multi-board directory rendering must NOT force --animate-interval or --target.
    opts.pop("animate_interval", None)
    opts.pop("target", None)

    key_fmt = "mb-%s-transparent" % fmt if (transparent and fmt == "png") else "mb-%s" % fmt
    cache_key = compute_cache_key(stdin_bytes, opts, key_fmt, d2_version)
    final_dir = os.path.join(cache_dir, "d2-%s" % cache_key)
    if os.path.isdir(final_dir):
        existing = _collect_dir_files(final_dir, fmt=fmt)
        if existing:
            return cache_key, existing

    tmp_work = tempfile.mkdtemp(prefix="d2-mb-tmp-", dir=cache_dir)
    out_target = os.path.join(tmp_work, "out.%s" % fmt)
    expected_dir = os.path.join(tmp_work, "out")
    staged_dir = os.path.join(tmp_work, "staged")

    argv = build_argv(
        binary,
        output_path=out_target,
        resolved_options=opts,
        fonts=fonts,
        timeout=timeout,
        fmt=fmt,
        no_xml_tag=(fmt == "svg"),
        salt=("d2%s" % cache_key[:12]) if fmt == "svg" else None,
    )
    _invoke_d2(
        argv,
        stdin_bytes,
        binary=binary,
        cwd=cwd,
        timeout=timeout,
        cleanup_path=tmp_work,
    )

    if os.path.isdir(expected_dir):
        shutil.move(expected_dir, staged_dir)
    elif os.path.isfile(out_target) and os.path.getsize(out_target) > 0:
        os.makedirs(staged_dir, exist_ok=True)
        shutil.move(out_target, os.path.join(staged_dir, "index.%s" % fmt))
    else:
        _cleanup(tmp_work)
        raise D2Error("d2 produced no multi-board output for format %r" % (fmt,))

    collected = _collect_dir_files(staged_dir, fmt=fmt)
    if not collected:
        _cleanup(tmp_work)
        raise D2Error("d2 produced an empty multi-board output for format %r" % (fmt,))

    if fmt == "png" and transparent:
        for abs_png in collected.values():
            _make_png_edge_transparent(abs_png)

    try:
        os.replace(staged_dir, final_dir)
    except OSError:
        # Parallel worker may already have populated final_dir.
        if not os.path.isdir(final_dir):
            _cleanup(tmp_work)
            raise
    finally:
        _cleanup(tmp_work)

    return cache_key, _collect_dir_files(final_dir, fmt=fmt)


# --------------------------------------------------------------------------- #
# Renderer replacement seam
# --------------------------------------------------------------------------- #

# The single indirection a child theme reassigns to replace *all* d2 rendering
# without overriding every builder visitor. The visitors in ``nodes.py`` never
# call :func:`render_d2` directly -- they call ``render.render_backend(...)``,
# which defaults to :func:`render_d2`. A child theme (or a test) can point it at
# any callable with the same signature -- e.g. a d2 HTTP service, a different
# diagram tool, or a fake -- like this::
#
#     import doxtr_d2.render as render
#     render.render_backend = my_render_fn  # (stdin_bytes, fmt, opts, image_dir, **kw) -> out_name
#
# Keep the signature and return contract identical to :func:`render_d2`
# (return the output filename relative to *image_dir*; raise
# :class:`~doxtr_d2.errors.D2Error` on failure) so the visitors are unchanged.
render_backend: Callable[..., str] = render_d2
render_multiboard_backend: Callable[..., Tuple[str, Dict[str, str]]] = (
    render_d2_multiboard
)


def _cleanup(path: str) -> None:
    """Best-effort removal of a temp file or directory."""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
