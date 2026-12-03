"""Board-tree parsing and ordering for multi-board D2 diagrams.

D2 compositions declare sub-boards via ``layers:``, ``scenarios:``, and
``steps:`` blocks (optionally nested). This module parses that hierarchy in
declaration order and reconciles it with both:

- D2's SVG/PNG directory output layout (where single-kind child groups omit the
  kind directory prefix and mixed-kind child groups include ``layers/``,
  ``scenarios/``, ``steps/``), and
- D2's multipage PDF page order (root, then depth-first ``layers``,
  ``scenarios``, ``steps``) so static builders (LaTeX/PDF, EPUB, Confluence)
  can expand every detail view in **level-by-level (BFS)** order after the
  root overview.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

BOARD_GROUP_KEYS = ("layers", "scenarios", "steps")
_GROUP_TO_KIND = {
    "layers": "layer",
    "scenarios": "scenario",
    "steps": "step",
}
_KIND_TO_GROUP = {v: k for k, v in _GROUP_TO_KIND.items()}

# Non-board attributes commonly written inside D2 blocks that are not shapes.
_NON_SHAPE_KEYS = frozenset(
    {
        "vars",
        "d2-config",
        "classes",
        "style",
        "shape",
        "link",
        "tooltip",
        "icon",
        "near",
        "direction",
        "grid-rows",
        "grid-columns",
        "grid-gap",
        "horizontal-gap",
        "vertical-gap",
        "label",
        "width",
        "height",
        "top",
        "left",
        "constraint",
        "source-arrowhead",
        "target-arrowhead",
        "class",
    }
)


@dataclass
class BoardNode:
    """One board in a multi-board D2 composition."""

    board_id: str
    key: str
    kind: str  # "root" | "layer" | "scenario" | "step"
    label: str
    target: str
    rel_path: str
    parent_id: Optional[str] = None
    depth: int = 0
    present: bool = True
    children: List["BoardNode"] = field(default_factory=list)

    @property
    def layers(self) -> List["BoardNode"]:
        return [c for c in self.children if c.kind == "layer"]

    @property
    def scenarios(self) -> List["BoardNode"]:
        return [c for c in self.children if c.kind == "scenario"]

    @property
    def steps(self) -> List["BoardNode"]:
        return [c for c in self.children if c.kind == "step"]

    def ancestor_ids(self, board_map: Dict[str, "BoardNode"]) -> List[str]:
        """Return ancestor ``board_id``s from top-most down to ``self.board_id``."""
        chain: List[str] = []
        cur: Optional[BoardNode] = self
        seen = set()
        while cur is not None and cur.board_id not in seen:
            seen.add(cur.board_id)
            if cur.present:
                chain.append(cur.board_id)
            cur = board_map.get(cur.parent_id) if cur.parent_id else None
        chain.reverse()
        return chain

    def breadcrumb_title(self, board_map: Dict[str, "BoardNode"]) -> str:
        """Return a human-readable title describing this board's position."""
        if self.kind == "root":
            return self.label
        ancestors = [
            board_map[aid]
            for aid in self.ancestor_ids(board_map)
            if aid in board_map and board_map[aid].kind != "root"
        ]
        parts = [node.label for node in ancestors] or [self.label]
        if self.kind == "layer":
            prefix = "Layer"
        elif self.kind == "scenario":
            prefix = "Scenario"
        elif self.kind == "step":
            # Steps already carry e.g. "Step 1" when numeric.
            return " › ".join(parts) if len(parts) > 1 else self.label
        else:
            prefix = self.kind.capitalize()
        return "%s: %s" % (prefix, " › ".join(parts))


def _prettify_key(key: str, kind: str) -> str:
    """Turn a D2 identifier key into a readable display label."""
    cleaned = key.strip().strip('"').strip("'")
    if kind == "step":
        if cleaned.isdigit():
            return "Step %s" % cleaned
        pretty = cleaned.replace("_", " ").replace("-", " ").strip()
        if pretty.lower().startswith("step "):
            return pretty
        return "Step %s" % pretty if pretty else "Step"
    pretty = cleaned.replace("_", " ").replace("-", " ").strip()
    return pretty or cleaned or kind.capitalize()


# --------------------------------------------------------------------------- #
# Tokenizer / brace-aware D2 board scanner
# --------------------------------------------------------------------------- #


def _skip_line_comment(src: str, pos: int) -> int:
    nl = src.find("\n", pos)
    return len(src) if nl == -1 else nl + 1


def _skip_quoted(src: str, pos: int, quote: str) -> Tuple[str, int]:
    """Read a single- or double-quoted D2 string starting at *pos*."""
    n = len(src)
    i = pos + 1
    out: List[str] = []
    while i < n:
        ch = src[i]
        if ch == "\\" and quote == '"' and i + 1 < n:
            out.append(src[i + 1])
            i += 2
            continue
        if ch == quote:
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    return "".join(out), n


def _skip_triple_quote(src: str, pos: int) -> int:
    end = src.find('"""', pos + 3)
    return len(src) if end == -1 else end + 3


def _skip_block_string(src: str, pos: int) -> int:
    """Skip a D2 block string (``|md ... |`` or ``||...||``) starting at ``|``."""
    n = len(src)
    # Count opening pipes (1 or more, e.g. `|` or `||`).
    pipes = 0
    i = pos
    while i < n and src[i] == "|":
        pipes += 1
        i += 1
    closing = "|" * pipes
    # Check optional delimiter tag immediately after pipes (e.g. `|md`, `|ts`).
    end = src.find(closing, i)
    return n if end == -1 else end + pipes


def _extract_statements(block_text: str) -> List[str]:
    """Split *block_text* into top-level D2 statements (at brace depth 0)."""
    stmts: List[str] = []
    n = len(block_text)
    i = 0
    depth = 0
    start = 0

    while i < n:
        ch = block_text[i]
        if ch == "#":
            i = _skip_line_comment(block_text, i)
            if depth == 0:
                piece = block_text[start:i].strip()
                if piece:
                    stmts.append(piece)
                start = i
            continue
        if block_text.startswith('"""', i):
            i = _skip_triple_quote(block_text, i)
            continue
        if ch in ('"', "'"):
            _, i = _skip_quoted(block_text, i, ch)
            continue
        if ch == "|":
            i = _skip_block_string(block_text, i)
            continue
        if ch == "{":
            depth += 1
            i += 1
            continue
        if ch == "}":
            if depth > 0:
                depth -= 1
            i += 1
            if depth == 0:
                piece = block_text[start:i].strip()
                if piece:
                    stmts.append(piece)
                start = i
            continue
        if depth == 0 and ch in ("\n", ";"):
            piece = block_text[start:i].strip()
            if piece:
                stmts.append(piece)
            i += 1
            start = i
            continue
        i += 1

    tail = block_text[start:].strip()
    if tail:
        stmts.append(tail)
    return stmts


def _strip_leading_comments(text: str) -> str:
    """Remove leading ``#`` and ``\"\"\"...\"\"\"`` comments and whitespace."""
    i = 0
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text[i] == "#":
            i = _skip_line_comment(text, i)
        elif text.startswith('"""', i):
            i = _skip_triple_quote(text, i)
        else:
            break
    return text[i:]


def _parse_key_token(text: str, pos: int) -> Tuple[str, int]:
    """Parse a bare or quoted key token starting at *pos*."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return "", pos
    if text[pos] in ('"', "'"):
        val, next_pos = _skip_quoted(text, pos, text[pos])
        return val, next_pos
    start = pos
    while pos < n and text[pos] not in (":", "{", "}", "\n", ";", "#"):
        pos += 1
    return text[start:pos].strip(), pos


def _split_top_level_colon(stmt: str) -> Optional[Tuple[str, str]]:
    """Split a top-level statement on its first ``:`` outside quotes/braces."""
    n = len(stmt)
    i = 0
    depth = 0
    while i < n:
        ch = stmt[i]
        if ch == "#":
            i = _skip_line_comment(stmt, i)
            continue
        if stmt.startswith('"""', i):
            i = _skip_triple_quote(stmt, i)
            continue
        if ch in ('"', "'"):
            _, i = _skip_quoted(stmt, i, ch)
            continue
        if ch == "|":
            i = _skip_block_string(stmt, i)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return stmt[:i].strip(), stmt[i + 1 :].strip()
        i += 1
    return None


def _extract_brace_body(rhs: str) -> Tuple[str, Optional[str]]:
    """Given a RHS after ``:``, extract ``(explicit_label, inner_block_text)``."""
    cleaned = rhs.strip()
    if not cleaned:
        return "", None
    n = len(cleaned)
    i = 0
    label = ""
    while i < n:
        ch = cleaned[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "#":
            i = _skip_line_comment(cleaned, i)
            continue
        if ch in ('"', "'") and not label:
            val, next_i = _skip_quoted(cleaned, i, ch)
            rest = cleaned[next_i:].strip()
            if rest.startswith("{"):
                label = val
                i = next_i
                continue
            return val, None
        if ch == "{":
            # Find matching closing brace.
            depth = 0
            j = i
            while j < n:
                c = cleaned[j]
                if c == "#":
                    j = _skip_line_comment(cleaned, j)
                    continue
                if cleaned.startswith('"""', j):
                    j = _skip_triple_quote(cleaned, j)
                    continue
                if c in ('"', "'"):
                    _, j = _skip_quoted(cleaned, j, c)
                    continue
                if c == "|":
                    j = _skip_block_string(cleaned, j)
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        return label, cleaned[i + 1 : j]
                j += 1
            return label, cleaned[i + 1 :]
        # Plain label text before `{` (unquoted), or pure scalar value.
        brace_idx = cleaned.find("{", i)
        if brace_idx == -1:
            return cleaned.strip(), None
        candidate_label = cleaned[i:brace_idx].strip()
        # Ignore block-string or import tokens.
        if not candidate_label.startswith(("|", "@")):
            label = candidate_label.strip('"').strip("'")
        i = brace_idx
    return label, None


def _expand_imports(
    script: str, cwd: Optional[str], _seen: Optional[set] = None
) -> str:
    """Resolve top-level/line ``...@file.d2`` spread imports when *cwd* exists."""
    if not cwd:
        return script
    seen = set(_seen or ())

    def _replace_spread(match: "re.Match[str]") -> str:
        indent = match.group("indent")
        rel_path = match.group("path").strip().strip('"').strip("'")
        if not rel_path.endswith(".d2"):
            rel_path = rel_path + ".d2"
        abs_path = os.path.normpath(os.path.join(cwd, rel_path))
        if abs_path in seen or not os.path.isfile(abs_path):
            return match.group(0)
        seen.add(abs_path)
        try:
            with open(abs_path, "r", encoding="utf-8") as handle:
                imported = handle.read()
        except OSError:
            return match.group(0)
        expanded = _expand_imports(imported, os.path.dirname(abs_path), seen)
        return "\n".join(
            (indent + line if line.strip() else line)
            for line in expanded.splitlines()
        )

    return re.sub(
        r"(?m)^(?P<indent>[ \t]*)\.\.\.@(?P<path>[^\s#]+)\s*$",
        _replace_spread,
        script,
    )


def _strip_key_quotes(raw_key: str) -> str:
    raw = raw_key.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
        return raw[1:-1]
    return raw


def _collect_parent_labels(
    statements: List[str],
) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Collect shape labels and ``link: layers.X`` labels from *statements*.

    Returns ``(shape_labels, link_target_labels)`` so that if the parent board
    declares ``doxtr_shop: "doxtr shop" { link: layers.doxtr_shop }`` while the
    layer block itself writes ``layers: { doxtr_shop: { ... } }``, the layer
    inherits ``"doxtr shop"`` as its display label.
    """
    shape_labels: Dict[str, str] = {}
    link_labels: Dict[str, str] = {}

    for raw in statements:
        stmt = _strip_leading_comments(raw)
        if not stmt:
            continue
        split = _split_top_level_colon(stmt)
        if not split:
            continue
        raw_key, rhs = split
        key = _strip_key_quotes(raw_key)
        if not key or key in BOARD_GROUP_KEYS or key in _NON_SHAPE_KEYS:
            continue
        # Skip edges (`a -> b`).
        if "->" in raw_key or "<-" in raw_key or "--" in raw_key or "<->" in raw_key:
            continue
        label, body = _extract_brace_body(rhs)
        display = label or key
        if label:
            shape_labels.setdefault(key, label)
        if body:
            for inner in _extract_statements(body):
                inner_clean = _strip_leading_comments(inner)
                inner_split = _split_top_level_colon(inner_clean)
                if not inner_split:
                    continue
                ik, irhs = inner_split
                if _strip_key_quotes(ik) == "link":
                    target_val = irhs.strip().replace('"', "").replace("'", "")
                    link_labels.setdefault(target_val, display)

    return shape_labels, link_labels


def _parse_block(
    block_text: str,
    *,
    parent: BoardNode,
    parent_target: str,
    cwd: Optional[str],
) -> None:
    """Recursively populate ``parent.children`` from *block_text*."""
    statements = _extract_statements(block_text)
    shape_labels, link_labels = _collect_parent_labels(statements)

    group_bodies: Dict[str, List[Tuple[str, str, Optional[str]]]] = {
        "layers": [],
        "scenarios": [],
        "steps": [],
    }

    for raw in statements:
        stmt = _strip_leading_comments(raw)
        if not stmt:
            continue
        split = _split_top_level_colon(stmt)
        if not split:
            continue
        raw_key, rhs = split
        key = _strip_key_quotes(raw_key)
        if key not in BOARD_GROUP_KEYS:
            continue
        _, inner = _extract_brace_body(rhs)
        if inner is None:
            continue
        for child_raw in _extract_statements(inner):
            child_clean = _strip_leading_comments(child_raw)
            if not child_clean:
                continue
            child_split = _split_top_level_colon(child_clean)
            if not child_split:
                # Bare child board key (e.g. empty board `draft`).
                ckey = _strip_key_quotes(child_clean)
                if ckey and ckey not in group_bodies[key]:
                    group_bodies[key].append((ckey, "", None))
                continue
            ckey_raw, crhs = child_split
            ckey = _strip_key_quotes(ckey_raw)
            if not ckey:
                continue
            clabel, cbody = _extract_brace_body(crhs)
            # Support `child: @subfile.d2` imports if file exists.
            if cbody is None and crhs.strip().startswith("@") and cwd:
                imp = crhs.strip()[1:].strip().strip('"').strip("'")
                if not imp.endswith(".d2"):
                    imp += ".d2"
                abs_imp = os.path.normpath(os.path.join(cwd, imp))
                if os.path.isfile(abs_imp):
                    try:
                        with open(abs_imp, "r", encoding="utf-8") as fh:
                            cbody = _expand_imports(fh.read(), os.path.dirname(abs_imp))
                    except OSError:
                        cbody = None
            group_bodies[key].append((ckey, clabel, cbody))

    # Build child BoardNode objects and assign D2 relative paths.
    active_groups = [g for g in BOARD_GROUP_KEYS if group_bodies[g]]
    include_group_prefix = len(active_groups) > 1

    # D2 base folder for this board's children ("" for root).
    parent_dir = "" if parent.board_id == "index" else (
        parent.board_id[:-len("/index")]
        if parent.board_id.endswith("/index")
        else parent.board_id
    )

    for group_name in active_groups:
        kind = _GROUP_TO_KIND[group_name]
        for ckey, explicit_label, cbody in group_bodies[group_name]:
            target_seg = (
                ckey
                if re.fullmatch(r"[A-Za-z0-9_.\-]+", ckey)
                else '"%s"' % ckey.replace('"', '\\"')
            )
            full_target = (
                "%s.%s.%s" % (parent_target, group_name, target_seg)
                if parent_target
                else "%s.%s" % (group_name, target_seg)
            )
            # Human-readable label precedence:
            # 1) explicit header label (`doxtr_shop: "Doxtr Shop" { ... }`)
            # 2) parent link target label (`box: "Shop" { link: layers.doxtr_shop }`)
            # 3) parent shape with identical key (`doxtr_shop: "doxtr shop"`)
            # 4) prettified key (`Step 1` / `doxtr shop`).
            resolved_label = (
                explicit_label
                or link_labels.get("%s.%s" % (group_name, ckey))
                or link_labels.get(full_target)
                or shape_labels.get(ckey)
                or _prettify_key(ckey, kind)
            )

            parts = [p for p in (parent_dir, group_name if include_group_prefix else "", ckey) if p]
            base_id = "/".join(parts)

            child = BoardNode(
                board_id=base_id,
                key=ckey,
                kind=kind,
                label=resolved_label,
                target=full_target,
                rel_path=base_id + ".svg",
                parent_id=parent.board_id,
                depth=parent.depth + 1,
            )
            if cbody:
                _parse_block(
                    cbody,
                    parent=child,
                    parent_target=full_target,
                    cwd=cwd,
                )
            if child.children:
                child.board_id = base_id + "/index"
                child.rel_path = child.board_id + ".svg"
                for grandchild in child.children:
                    grandchild.parent_id = child.board_id

            parent.children.append(child)


def parse_board_tree(script: str, cwd: Optional[str] = None) -> BoardNode:
    """Parse a D2 *script* into a hierarchy of :class:`BoardNode` objects."""
    expanded = _expand_imports(script or "", cwd)
    root = BoardNode(
        board_id="index",
        key="",
        kind="root",
        label="Overview",
        target="",
        rel_path="index.svg",
        parent_id=None,
        depth=0,
        present=True,
    )
    _parse_block(expanded, parent=root, parent_target="", cwd=cwd)
    return root


# --------------------------------------------------------------------------- #
# Traversal orders: DFS (D2 PDF page order) vs BFS (level-by-level)
# --------------------------------------------------------------------------- #


def dfs_boards(root: BoardNode, include_root: bool = True) -> List[BoardNode]:
    """Return boards in D2's multipage PDF pre-order (root, layers, scenarios, steps)."""
    result: List[BoardNode] = []

    def _walk(node: BoardNode, emit_self: bool) -> None:
        if emit_self and node.present:
            result.append(node)
        for group_children in (node.layers, node.scenarios, node.steps):
            for child in group_children:
                _walk(child, True)

    _walk(root, include_root)
    return result


def bfs_boards(root: BoardNode, include_root: bool = True) -> List[BoardNode]:
    """Return boards in breadth-first (level-by-level) order."""
    result: List[BoardNode] = []
    queue: deque[BoardNode] = deque()
    if include_root and root.present:
        queue.append(root)
    else:
        for child in root.children:
            queue.append(child)

    while queue:
        node = queue.popleft()
        if node.present:
            result.append(node)
        for child in node.children:
            queue.append(child)
    return result


def build_board_map(boards: Iterable[BoardNode]) -> Dict[str, BoardNode]:
    """Return ``{board_id: BoardNode}`` for a sequence of boards."""
    return {b.board_id: b for b in boards}


# --------------------------------------------------------------------------- #
# Reconciliation against actual rendered files & multipage PDF pages
# --------------------------------------------------------------------------- #


def _set_depths(node: BoardNode, depth: int) -> None:
    node.depth = depth
    for child in node.children:
        _set_depths(child, depth + 1)


def reconcile_rendered_dir(
    root: BoardNode,
    rendered_files: Dict[str, str],
    ext: str,
) -> Tuple[List[BoardNode], Dict[str, str], str]:
    """Reconcile *root* board tree against actual rendered files from ``d2``.

    Args:
        root: parsed :class:`BoardNode` hierarchy.
        rendered_files: ``{rel_posix_path: abs_path}`` from ``d2``.
        ext: output extension without dot (e.g. ``"svg"`` or ``"png"``).

    Returns:
        ``(ordered_boards_bfs, board_id_to_abs_path, initial_board_id)``.
    """
    clean_ext = ext.lstrip(".").lower()
    suffix = ".%s" % clean_ext
    norm_files: Dict[str, str] = {}
    for k, v in rendered_files.items():
        norm_k = posixpath.normpath(k).lstrip("./")
        if posixpath.basename(norm_k).startswith(".") or not norm_k.lower().endswith(suffix):
            continue
        norm_files[norm_k] = v
    root_file = "index.%s" % clean_ext
    has_root = root_file in norm_files
    root.present = has_root
    root.rel_path = root_file

    if not has_root:
        for child in root.children:
            _set_depths(child, 0)

    def _expected_rel(node: BoardNode) -> str:
        if node.board_id == "index":
            return "index.%s" % clean_ext
        return "%s.%s" % (node.board_id, clean_ext)

    # First pass: match every parsed node to an actual rendered file.
    board_files: Dict[str, str] = {}
    used_rels = set()

    for node in bfs_boards(root, include_root=has_root):
        cand = _expected_rel(node)
        if cand in norm_files:
            node.rel_path = cand
            board_files[node.board_id] = norm_files[cand]
            used_rels.add(cand)
            continue
        # Fallback: try toggling /index vs leaf or kind prefix.
        stem = cand[: -(len(clean_ext) + 1)]
        alts = [
            "%s/index.%s" % (stem, clean_ext),
            stem.replace("/index", "") + "." + clean_ext,
        ]
        matched = next((a for a in alts if a in norm_files and a not in used_rels), None)
        if matched:
            node.rel_path = matched
            board_files[node.board_id] = norm_files[matched]
            used_rels.add(matched)
        else:
            node.present = False

    # Second pass: attach any extra rendered files not discovered by static parse.
    for rel, abs_path in sorted(norm_files.items()):
        if rel in used_rels:
            continue
        stem = rel[: -(len(clean_ext) + 1)] if rel.endswith(suffix) else rel
        key = stem.split("/")[-2] if stem.endswith("/index") and "/" in stem else stem.split("/")[-1]
        kind = "layer"
        for grp, k in _GROUP_TO_KIND.items():
            if rel.startswith(grp + "/") or ("/" + grp + "/") in rel:
                kind = k
                break
        extra = BoardNode(
            board_id=stem,
            key=key,
            kind=kind,
            label=_prettify_key(key, kind),
            target="%s.%s" % (_KIND_TO_GROUP.get(kind, "layers"), key),
            rel_path=rel,
            parent_id="index" if has_root else None,
            depth=1 if has_root else 0,
            present=True,
        )
        root.children.append(extra)
        board_files[extra.board_id] = abs_path
        used_rels.add(rel)

    ordered = [b for b in bfs_boards(root, include_root=has_root) if b.board_id in board_files]
    if not ordered and norm_files:
        # Degenerate single-file fallback.
        first_rel, first_abs = next(iter(sorted(norm_files.items())))
        fallback = BoardNode(
            board_id="index",
            key="",
            kind="root",
            label="Overview",
            target="",
            rel_path=first_rel,
            depth=0,
            present=True,
        )
        return [fallback], {"index": first_abs}, "index"

    initial_id = (
        "index"
        if has_root and "index" in board_files
        else (ordered[0].board_id if ordered else "index")
    )
    return ordered, board_files, initial_id


def count_pdf_pages(pdf_path: str) -> int:
    """Return the page count of *pdf_path* using pypdf, pdfinfo, or byte scan."""
    try:
        import pypdf  # type: ignore[import-not-found]

        return max(1, len(pypdf.PdfReader(pdf_path).pages))
    except Exception:
        pass
    if shutil.which("pdfinfo"):
        try:
            proc = subprocess.run(
                ["pdfinfo", pdf_path],
                capture_output=True,
                text=True,
                check=False,
            )
            match = re.search(r"Pages:\s+(\d+)", proc.stdout or "")
            if match:
                return max(1, int(match.group(1)))
        except OSError:
            pass
    try:
        with open(pdf_path, "rb") as handle:
            data = handle.read()
        count = len(re.findall(rb"/Type\s*/Page\b", data))
        if count >= 1:
            return count
    except OSError:
        pass
    return 1


def map_pdf_pages_bfs(root: BoardNode, pdf_path: str) -> List[Tuple[BoardNode, int]]:
    """Map multipage PDF pages (DFS pre-order) into level-by-level (BFS) order.

    Returns a list of ``(BoardNode, one_based_page_num)`` sorted by BFS order.
    """
    total_pages = count_pdf_pages(pdf_path)
    dfs_with_root = dfs_boards(root, include_root=True)
    dfs_no_root = dfs_boards(root, include_root=False)

    if total_pages == len(dfs_with_root):
        include_root = True
        dfs_list = dfs_with_root
    elif total_pages == len(dfs_no_root):
        include_root = False
        root.present = False
        for child in root.children:
            _set_depths(child, 0)
        dfs_list = dfs_no_root
    else:
        # Page count could not be reconciled cleanly with the static parse
        # (e.g. complex external imports). Emit sequential fallback labels so
        # every PDF page is still included without losing boards.
        return [
            (
                BoardNode(
                    board_id="page-%d" % page_num,
                    key="page-%d" % page_num,
                    kind="root" if page_num == 1 else "layer",
                    label="Overview" if page_num == 1 else "Board %d" % page_num,
                    target="",
                    rel_path="page-%d.pdf" % page_num,
                    depth=0 if page_num == 1 else 1,
                ),
                page_num,
            )
            for page_num in range(1, total_pages + 1)
        ]

    page_by_id: Dict[str, int] = {
        node.board_id: idx for idx, node in enumerate(dfs_list, start=1)
    }
    ordered_bfs = bfs_boards(root, include_root=include_root)
    return [
        (node, page_by_id[node.board_id])
        for node in ordered_bfs
        if node.board_id in page_by_id
    ]
