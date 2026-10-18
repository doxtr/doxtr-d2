"""Link handling for d2 diagrams (``:ref:`` / ``:xlink:`` / raw URIs).

d2 ``link:`` fields can carry Sphinx cross-references. This module rewrites them
at render time so they resolve correctly for the active builder. Keeping link
policy in its own module (rather than inlined into ``render.py`` or the visitors)
is deliberate: a child theme can replace link handling wholesale without touching
rendering.

Three link kinds are supported (plan §7):

- **Internal xrefs** -- ``link: :ref:`target``` (and other domain roles like
  ``:doc:`` / ``:py:class:``). Resolved into a builder-correct relative URI. On
  the LaTeX/PDF path a relative-file URI is meaningless inside a single PDF, so
  internal xrefs are **dropped** (label kept, no link).
- **``doxtr-xlink``** -- ``link: :xlink:`link-id``` resolves to a plain external
  URL. ids are defined in ``.xlink`` files under ``xlink_directory`` (relative
  to the Sphinx source dir). Degrades gracefully when ``doxtr-xlink`` is not
  installed/configured or the id is unknown.
- **Raw URLs / custom URI schemes** -- any ``link: <uri>`` that is not a role
  passes through, scheme-agnostically (``x-devonthink-item://``, ``mailto:``,
  ``obsidian://``, ``https:``). ``javascript:``/``data:``/``vbscript:`` are an
  XSS vector in SVG and are stripped with a warning by default; policy is
  configurable via ``d2_allowed_link_schemes``.

**Constraint (inherited from mp):** a ``link:`` carrying a role must be on its
own line -- ``x: { link: :ref:`t` }`` on one line does *not* work. This is
covered by :data:`LINK_ROLE_RE` and documented in the README.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sphinx.errors import NoUri

# Schemes that are an XSS vector in interactive SVG output and are stripped by
# default. Users who genuinely need e.g. ``data:`` opt in via
# ``d2_allowed_link_schemes``.
DEFAULT_DENYLIST_SCHEMES = frozenset({"javascript", "data", "vbscript"})

# Scheme-agnostic absolute-URI detection: ``scheme:`` (letters, then
# letters/digits/+/-/. ) or protocol-relative ``//``.
_ABS_URI_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:|^//")

# The mp-inherited constraint: a ``link:`` carrying a value must be on its own
# line. Captures the indentation, and the value after ``link:``. Exposed so the
# rewrite pass and the tests share one spelling of the pattern.
LINK_ROLE_RE = re.compile(r"(?m)^(?P<indent>[ \t]*)link\s*:\s*(?P<value>\S.*?)\s*$")

# A role reference: ``:ref:`target``` or ``:py:class:`X``` or ``:xlink:`id```.
# Captures the role name (with optional domain prefix) and the target text.
_ROLE_RE = re.compile(r"^:(?P<role>[\w+.\-]+(?::[\w+.\-]+)?):`(?P<target>[^`]+)`$")

# Roles that resolve to *internal* document targets (HTML-only in a PDF).
_INTERNAL_ROLES = frozenset({"ref", "doc", "any", "std:ref", "std:doc"})


def uri_scheme(uri: str) -> Optional[str]:
    """Return the lowercase scheme of *uri*, or ``None`` if it has none.

    ``"https://x"`` -> ``"https"``; ``"mailto:a@b"`` -> ``"mailto"``;
    ``"//x"`` -> ``None`` (protocol-relative, no scheme); ``"page.html"`` ->
    ``None`` (relative).
    """
    match = re.match(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):", uri)
    return match.group(1).lower() if match else None


def is_external_uri(uri: str) -> bool:
    """True if *uri* is absolute/external (has a scheme or is ``//``-relative).

    Relative internal links (``page.html``, ``../x#y``) return ``False`` and are
    the only links that get path-rewritten relative to the image dir.
    """
    return bool(_ABS_URI_RE.match(uri))


def scheme_allowed(
    uri: str,
    allowed_schemes: Optional[Sequence[str]] = None,
) -> bool:
    """Apply the link-scheme policy to *uri*.

    Args:
        uri: the target URI.
        allowed_schemes: ``None`` means "all schemes except the denylist
            :data:`DEFAULT_DENYLIST_SCHEMES`"; an explicit sequence restricts to
            exactly those schemes.

    Returns:
        ``True`` if the link may be emitted, ``False`` if it must be stripped.

    Relative links (no scheme) are always allowed -- they are internal targets,
    not a scheme-injection vector.
    """
    scheme = uri_scheme(uri)
    if scheme is None:
        return True
    if allowed_schemes is None:
        return scheme not in DEFAULT_DENYLIST_SCHEMES
    return scheme in {s.lower() for s in allowed_schemes}


def parse_role(value: str) -> Optional[Tuple[str, str]]:
    """Parse a role reference ``:role:`target``` into ``(role, target)``.

    Returns ``None`` if *value* is not a role reference (e.g. a raw URI).
    """
    match = _ROLE_RE.match(value.strip())
    if not match:
        return None
    return match.group("role"), match.group("target")


def _resolve_ref(builder: Any, docname: Optional[str], target: str) -> Optional[str]:
    """Resolve a ``:ref:`` / ``:doc:`` target to a builder-relative URI.

    Returns the URI (as the current document would link to it), or ``None`` when
    the target cannot be resolved.
    """
    env = getattr(builder, "env", None)
    if env is None or docname is None:
        return None

    std = env.get_domain("std") if hasattr(env, "get_domain") else None

    # :doc: target -> a docname (possibly relative to the current doc).
    labels = getattr(std, "labels", {}) if std else {}
    anonlabels = getattr(std, "anonlabels", {}) if std else {}

    if target in labels:
        todocname, labelid, _sectname = labels[target]
    elif target in anonlabels:
        todocname, labelid = anonlabels[target]
    else:
        # Treat as a :doc:-style docname reference.
        docname_target = target.lstrip("/")
        if docname_target in getattr(env, "all_docs", {}):
            todocname, labelid = docname_target, ""
        else:
            return None

    try:
        uri = builder.get_relative_uri(docname, todocname)
    except (NoUri, KeyError, ValueError):
        # Builder may not support relative URIs (NoUri), or the target/docname
        # is not addressable for this build (KeyError/ValueError). Any of these
        # means "cannot link"; broader failures are real bugs and must surface.
        return None
    if labelid:
        uri = "%s#%s" % (uri, labelid)
    return uri


def _parse_xlink_files(source_dir: str) -> Dict[str, str]:
    """Parse ``.xlink`` files under *source_dir* into an ``id -> url`` map.

    Mirrors ``doxtr-xlink``'s own parsing: each non-comment, non-blank line is
    ``id :: title :: url`` (an optional 4th ``:: tags`` field is ignored). Nested
    ``.xlink`` metadata directories are skipped, matching the library. Malformed
    lines are skipped silently -- ``doxtr-xlink`` itself warns about them at
    build time, so we do not duplicate the diagnostics here.
    """
    links: Dict[str, str] = {}
    for root, dirs, files in os.walk(source_dir):
        if ".xlink" in dirs:
            dirs.remove(".xlink")
        for filename in files:
            if not filename.endswith(".xlink"):
                continue
            try:
                with open(
                    os.path.join(root, filename), "r", encoding="utf-8-sig"
                ) as handle:
                    for line in handle:
                        clean = line.strip()
                        if not clean or clean.startswith("#"):
                            continue
                        if " :: " not in clean:
                            continue
                        parts = [p.strip() for p in clean.split(" :: ", 3)]
                        # ``id :: title :: url`` (tags optional) -> url is parts[2].
                        if len(parts) >= 3 and parts[0]:
                            links[parts[0]] = parts[2]
            except OSError:
                # Unreadable file -> treat as absent (graceful degradation).
                continue
    return links


def _resolve_xlink(builder: Any, target: str) -> Optional[str]:
    """Resolve a ``:xlink:`id``` target to an external URL.

    Reads ``doxtr-xlink``'s ``.xlink`` files (under ``xlink_directory`` relative
    to the Sphinx source dir) when present; returns ``None`` (graceful
    degradation) when doxtr-xlink is not installed/configured or the id is
    unknown.
    """
    config = getattr(builder, "config", None)
    env = getattr(builder, "env", None)
    if config is None or env is None:
        return None
    srcdir = getattr(env, "srcdir", None)
    if not srcdir:
        return None
    # ``xlink_directory`` defaults to 'xlinks' in doxtr-xlink; absence of the
    # config value means the extension is not loaded -> degrade gracefully.
    xlink_directory = getattr(config, "xlink_directory", None)
    if not xlink_directory:
        return None
    source_dir = os.path.normpath(os.path.join(srcdir, xlink_directory))
    if not os.path.isdir(source_dir):
        return None
    url = _parse_xlink_files(source_dir).get(target)
    return url or None


def rewrite_links(
    script: str,
    *,
    docname: Optional[str] = None,
    builder: Any = None,
    config: Any = None,
) -> Tuple[str, List[str]]:
    """Rewrite ``link:`` fields in a d2 *script* for the active builder.

    - Role links (``:ref:``/``:doc:``/``:xlink:``/...) are resolved; internal
      xrefs are dropped on the LaTeX/PDF path (kept as a plain label).
    - Absolute/custom-scheme URIs pass through subject to the scheme policy
      (denylisted schemes stripped with a warning).
    - Unresolvable role links are stripped with a warning.

    Returns:
        ``(rewritten_script, warnings)`` -- *warnings* are human-readable
        strings the caller logs at the node location.
    """
    if config is None and builder is not None:
        config = getattr(builder, "config", None)

    allowed_schemes = getattr(config, "d2_allowed_link_schemes", None)
    is_latex = getattr(builder, "name", "") == "latex"
    warnings: List[str] = []

    def _replace(match: "re.Match[str]") -> str:
        indent = match.group("indent")
        value = match.group("value")
        role = parse_role(value)

        if role is not None:
            role_name, target = role
            return _rewrite_role(
                indent, role_name, target, builder, docname, is_latex, warnings
            )

        # Raw URI (absolute/custom scheme) or relative internal link.
        if is_external_uri(value):
            if not scheme_allowed(value, allowed_schemes):
                warnings.append(
                    "d2 link uses a disallowed URI scheme %r; stripped "
                    "(configure d2_allowed_link_schemes to permit it)" % (value,)
                )
                return "%s# link stripped (disallowed scheme)" % indent
            return match.group(0)

        # Relative internal link: leave as-is (author-relative). A full
        # image-dir-relative recompute would need the target's on-disk path,
        # which relative literals do not carry; roles are the supported path.
        return match.group(0)

    rewritten = LINK_ROLE_RE.sub(_replace, script)
    return rewritten, warnings


def _rewrite_role(
    indent: str,
    role_name: str,
    target: str,
    builder: Any,
    docname: Optional[str],
    is_latex: bool,
    warnings: List[str],
) -> str:
    """Rewrite a single ``link: :role:`target``` line to a resolved URI line."""
    # TODO(extensibility): the xlink / internal-role / generic-role branches
    # below could be expressed as an ordered resolver list
    # (``[(predicate, resolver), ...]``) so a child theme can register a new
    # role kind without editing this function. Left as an if-ladder for now to
    # avoid churn in the well-tested link path (item 9).
    normalized = role_name.split(":")[-1]

    if normalized == "xlink":
        uri = _resolve_xlink(builder, target)
        if uri is None:
            warnings.append(
                "d2 :xlink: target %r could not be resolved (is "
                "doxtr-xlink installed and configured?); link dropped"
                % (target,)
            )
            return "%s# xlink %r unresolved" % (indent, target)
        return "%slink: %s" % (indent, uri)

    if normalized in _INTERNAL_ROLES:
        # Internal xref: HTML-only. On the PDF path a relative-file URI is
        # meaningless inside a single document, so drop the link (keep label).
        if is_latex:
            return "%s# internal :%s: %r omitted in PDF" % (
                indent,
                normalized,
                target,
            )
        uri = _resolve_ref(builder, docname, target)
        if uri is None:
            warnings.append(
                "d2 :%s: target %r could not be resolved; link dropped"
                % (normalized, target)
            )
            return "%s# :%s: %r unresolved" % (indent, normalized, target)
        return "%slink: %s" % (indent, uri)

    # Any other domain role (e.g. :py:class:) -- resolve like a ref target.
    uri = _resolve_ref(builder, docname, target)
    if uri is None:
        warnings.append(
            "d2 :%s: target %r could not be resolved; link dropped"
            % (role_name, target)
        )
        return "%s# :%s: %r unresolved" % (indent, role_name, target)
    if is_latex and not is_external_uri(uri):
        return "%s# internal :%s: %r omitted in PDF" % (indent, role_name, target)
    return "%slink: %s" % (indent, uri)


def redirect_links_to_blank_page(svg_text: str) -> str:
    """Add ``target="_blank"`` to ``<a href>`` elements lacking one (SVG).

    Mirrors the mp behavior: opens diagram links in a new tab/page. Applied to
    the temp SVG file before the atomic replace (plan §6 step 8). Idempotent --
    an ``<a>`` that already has a ``target`` is left unchanged.
    """
    def _add_target(match: "re.Match[str]") -> str:
        tag = match.group(0)
        if "target=" in tag:
            return tag
        return tag[:-1] + ' target="_blank">'

    return re.sub(r"<a\b[^>]*>", _add_target, svg_text)
