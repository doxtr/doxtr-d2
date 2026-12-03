"""Unit tests for :mod:`doxtr_d2.boards` (parsing, DFS/BFS order, PDF mapping)."""

from __future__ import annotations

import shutil

import pytest

from doxtr_d2 import boards

_HAVE_D2 = shutil.which("d2") is not None


def test_parse_nested_layers_scenarios_steps():
    script = '''
    # Top-level comment with layers: fake
    doxtr_shop: "doxtr shop" {
      link: layers.doxtr_shop
    }
    login: "login" {
      link: layers.login
    }
    note: |md
      layers: { fake_in_md: { a -> b } }
    |

    layers: {
      doxtr_shop: {
        frontend -> backend -> db
        backend.link: layers.backend_detail
        layers: {
          backend_detail: "Backend Internals" {
            api -> worker
          }
        }
      }
      login: {
        keycloak -> db
      }
    }
    scenarios: {
      outage: {
        login.style.fill: red
      }
    }
    steps: {
      1: { doxtr_shop -> login: auth }
      2: "Return Token" { login -> doxtr_shop }
    }
    '''
    tree = boards.parse_board_tree(script)
    dfs = boards.dfs_boards(tree)
    bfs = boards.bfs_boards(tree)

    # Note in |md ... | must be ignored.
    assert [b.board_id for b in dfs] == [
        "index",
        "layers/doxtr_shop/index",
        "layers/doxtr_shop/backend_detail",
        "layers/login",
        "scenarios/outage",
        "steps/1",
        "steps/2",
    ]
    # BFS visits Overview -> Level 1 (doxtr_shop, login, outage, 1, 2) -> Level 2 (backend_detail).
    assert [b.board_id for b in bfs] == [
        "index",
        "layers/doxtr_shop/index",
        "layers/login",
        "scenarios/outage",
        "steps/1",
        "steps/2",
        "layers/doxtr_shop/backend_detail",
    ]

    bmap = boards.build_board_map(bfs)
    assert bmap["layers/doxtr_shop/index"].label == "doxtr shop"
    assert bmap["layers/doxtr_shop/backend_detail"].label == "Backend Internals"
    assert bmap["steps/1"].label == "Step 1"
    assert bmap["steps/2"].label == "Return Token"
    assert (
        bmap["layers/doxtr_shop/backend_detail"].breadcrumb_title(bmap)
        == "Layer: doxtr shop › Backend Internals"
    )


def test_parse_single_group_omits_kind_prefix():
    script = '''
    a: "Service A" { link: layers.a }
    layers: {
      a: { x -> y }
      b: { p -> q }
    }
    '''
    tree = boards.parse_board_tree(script)
    bfs = boards.bfs_boards(tree)
    assert [b.board_id for b in bfs] == ["index", "a", "b"]
    assert bfs[1].rel_path == "a.svg"
    assert bfs[1].label == "Service A"


def test_empty_root_reconcile(tmp_path):
    script = '''
    layers: {
      canary: { a -> b }
      production: { c -> d }
    }
    '''
    tree = boards.parse_board_tree(script)
    c_file = tmp_path / "canary.svg"
    p_file = tmp_path / "production.svg"
    c_file.write_text("<svg/>", encoding="utf-8")
    p_file.write_text("<svg/>", encoding="utf-8")

    ordered, file_map, initial = boards.reconcile_rendered_dir(
        tree,
        {"canary.svg": str(c_file), "production.svg": str(p_file)},
        "svg",
    )
    assert [b.board_id for b in ordered] == ["canary", "production"]
    assert initial == "canary"
    assert file_map == {"canary": str(c_file), "production": str(p_file)}


def test_expand_spread_import(tmp_path):
    (tmp_path / "sub.d2").write_text(
        "layers: {\n  sub_layer: { x -> y }\n}\n", encoding="utf-8"
    )
    tree = boards.parse_board_tree("a -> b\n...@sub\n", cwd=str(tmp_path))
    assert [b.board_id for b in boards.bfs_boards(tree)] == ["index", "sub_layer"]


def test_map_pdf_pages_bfs_order(tmp_path, monkeypatch):
    script = '''
    a -> b
    layers: {
      one: {
        x -> y
        layers: {
          sub: { m -> n }
        }
      }
      two: { p -> q }
    }
    '''
    tree = boards.parse_board_tree(script)
    pdf_path = tmp_path / "fake.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n/Type /Page\n/Type /Page\n/Type /Page\n/Type /Page\n")
    monkeypatch.setattr(boards, "count_pdf_pages", lambda p: 4)
    mapped = boards.map_pdf_pages_bfs(tree, str(pdf_path))
    assert [(b.board_id, pg) for b, pg in mapped] == [
        ("index", 1),
        ("one/index", 2),
        ("two", 4),
        ("one/sub", 3),
    ]


def test_map_pdf_pages_empty_root(tmp_path, monkeypatch):
    script = "layers: {\n  boot: { a -> b }\n  run: { c -> d }\n}\n"
    tree = boards.parse_board_tree(script)
    pdf_path = tmp_path / "emptyroot.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(boards, "count_pdf_pages", lambda p: 2)
    mapped = boards.map_pdf_pages_bfs(tree, str(pdf_path))
    assert [(b.board_id, pg) for b, pg in mapped] == [("boot", 1), ("run", 2)]


def test_map_pdf_pages_fallback_when_count_mismatch(tmp_path, monkeypatch):
    tree = boards.parse_board_tree("a -> b\nlayers: { one: { x -> y } }")
    pdf_path = tmp_path / "odd.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(boards, "count_pdf_pages", lambda p: 5)
    mapped = boards.map_pdf_pages_bfs(tree, str(pdf_path))
    assert len(mapped) == 5
    assert [pg for _, pg in mapped] == [1, 2, 3, 4, 5]


@pytest.mark.skipif(not _HAVE_D2, reason="d2 binary not installed")
def test_reconcile_matches_real_d2_mixed_output(tmp_path):
    from doxtr_d2 import render

    script = '''
    doxtr_shop: "doxtr shop" { link: layers.doxtr_shop }
    login: "login" { link: layers.login }
    doxtr_shop -> login

    layers: {
      doxtr_shop: {
        frontend -> backend -> db
        backend.link: layers.backend_detail
        layers: {
          backend_detail: { api -> worker }
        }
      }
      login: {
        keycloak -> db
      }
    }
    scenarios: {
      outage: { login.style.fill: red }
    }
    steps: {
      1: { doxtr_shop -> login: step1 }
    }
    '''
    _, files = render.render_d2_multiboard(
        script.encode("utf-8"), "svg", {"pad": 40}, str(tmp_path)
    )
    tree = boards.parse_board_tree(script)
    ordered, file_map, initial = boards.reconcile_rendered_dir(tree, files, "svg")
    assert initial == "index"
    assert len(ordered) == len(files) == 6
    assert set(b.board_id for b in ordered) == {
        "index",
        "layers/doxtr_shop/index",
        "layers/doxtr_shop/backend_detail",
        "layers/login",
        "scenarios/outage",
        "steps/1",
    }
    assert all(b.board_id in file_map for b in ordered)


def test_reconcile_ignores_d2_manifest_and_non_matching_files():
    tree = boards.parse_board_tree("a -> b\nlayers: { detail: { x -> y } }")
    rendered = {
        ".d2-board-output-manifest-v1.json": "/cache/.d2-board-output-manifest-v1.json",
        "index.svg": "/cache/index.svg",
        "detail.svg": "/cache/detail.svg",
        "notes.txt": "/cache/notes.txt",
    }
    ordered, file_map, initial = boards.reconcile_rendered_dir(tree, rendered, "svg")
    assert initial == "index"
    assert [b.board_id for b in ordered] == ["index", "detail"]
    assert set(file_map) == {"index", "detail"}
