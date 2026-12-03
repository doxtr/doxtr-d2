(() => {
  "use strict";

  function parseManifest(viewer) {
    const script = viewer.querySelector("script.doxtr-d2-manifest");
    if (!script) return null;
    try {
      return JSON.parse(script.textContent || "{}");
    } catch (_) {
      return null;
    }
  }

  function createEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = text;
    return el;
  }

  function initViewer(viewer) {
    if (viewer.dataset.doxtrD2Ready === "true") return;
    const manifest = parseManifest(viewer);
    if (!manifest || !manifest.boards) return;
    viewer.dataset.doxtrD2Ready = "true";

    const boards = manifest.boards;
    const boardEls = new Map();
    viewer.querySelectorAll(".doxtr-d2-board[data-board-id]").forEach((el) => {
      boardEls.set(el.getAttribute("data-board-id"), el);
    });

    const backBtn = viewer.querySelector('[data-d2-action="back"]');
    const upBtn = viewer.querySelector('[data-d2-action="up"]');
    const breadcrumbsEl = viewer.querySelector(".doxtr-d2-breadcrumbs");
    const controlsEl = viewer.querySelector(".doxtr-d2-controls");
    const stageEl = viewer.querySelector(".doxtr-d2-stage");

    let initialId =
      viewer.getAttribute("data-initial-board") || manifest.initial || "index";
    if (!boardEls.has(initialId) && boardEls.size > 0) {
      initialId = boardEls.keys().next().value;
    }

    const history = [initialId];
    let currentId = initialId;

    function makeBoardButton(id, label, active, extraClass, prefixIcon) {
      const btn = createEl(
        "button",
        "doxtr-d2-pill" + (extraClass ? " " + extraClass : "")
      );
      btn.type = "button";
      btn.setAttribute("aria-pressed", active ? "true" : "false");
      if (active) btn.classList.add("is-active");
      btn.textContent = prefixIcon ? prefixIcon + " " + label : label;
      btn.addEventListener("click", () => {
        if (id !== currentId) showBoard(id, true);
      });
      return btn;
    }

    function renderBreadcrumbs(board) {
      if (!breadcrumbsEl) return;
      breadcrumbsEl.innerHTML = "";
      const trail = Array.isArray(board.ancestors) ? board.ancestors : [];
      if (!trail.length) return;
      trail.forEach((crumb, idx) => {
        if (idx > 0) {
          const sep = createEl("span", "doxtr-d2-crumb-sep", "\u203A");
          sep.setAttribute("aria-hidden", "true");
          breadcrumbsEl.appendChild(sep);
        }
        const isLast = idx === trail.length - 1;
        if (isLast) {
          const cur = createEl("span", "doxtr-d2-crumb is-current", crumb.label);
          cur.setAttribute("aria-current", "location");
          breadcrumbsEl.appendChild(cur);
        } else {
          const btn = createEl("button", "doxtr-d2-crumb-btn", crumb.label);
          btn.type = "button";
          btn.addEventListener("click", () => showBoard(crumb.id, true));
          breadcrumbsEl.appendChild(btn);
        }
      });
    }

    function renderGroup(labelText, items, activeId, baseBoard, opts) {
      if (!items || !items.length) return;
      const group = createEl("div", "doxtr-d2-group");
      group.appendChild(createEl("span", "doxtr-d2-group-label", labelText));
      const pills = createEl("div", "doxtr-d2-pills");

      if (opts && opts.prevNext) {
        const allIds = baseBoard ? [baseBoard.id, ...items] : [...items];
        const idx = allIds.indexOf(activeId);
        const prevBtn = createEl("button", "doxtr-d2-pill doxtr-d2-step-nav", "\u25C0 Prev");
        prevBtn.type = "button";
        prevBtn.disabled = idx <= 0;
        prevBtn.addEventListener("click", () => {
          if (idx > 0) showBoard(allIds[idx - 1], true);
        });
        pills.appendChild(prevBtn);

        if (baseBoard) {
          pills.appendChild(
            makeBoardButton(
              baseBoard.id,
              baseBoard.label,
              activeId === baseBoard.id,
              "doxtr-d2-pill-base"
            )
          );
        }
        items.forEach((cid) => {
          const child = boards[cid];
          if (!child) return;
          pills.appendChild(
            makeBoardButton(cid, child.label, activeId === cid, "doxtr-d2-pill-step")
          );
        });

        const nextBtn = createEl("button", "doxtr-d2-pill doxtr-d2-step-nav", "Next \u25B6");
        nextBtn.type = "button";
        nextBtn.disabled = idx === -1 || idx >= allIds.length - 1;
        nextBtn.addEventListener("click", () => {
          if (idx >= 0 && idx < allIds.length - 1) showBoard(allIds[idx + 1], true);
        });
        pills.appendChild(nextBtn);
      } else {
        if (baseBoard && opts && opts.includeBase) {
          pills.appendChild(
            makeBoardButton(
              baseBoard.id,
              baseBoard.label,
              activeId === baseBoard.id,
              "doxtr-d2-pill-base"
            )
          );
        }
        items.forEach((cid) => {
          const child = boards[cid];
          if (!child) return;
          pills.appendChild(
            makeBoardButton(
              cid,
              child.label,
              activeId === cid,
              opts && opts.kindClass,
              opts && opts.prefixIcon
            )
          );
        });
      }

      group.appendChild(pills);
      controlsEl.appendChild(group);
    }

    function renderControls(board) {
      if (!controlsEl) return;
      controlsEl.innerHTML = "";

      const base =
        board.base_id && boards[board.base_id] ? boards[board.base_id] : null;
      const realBase = base && base.id !== "__virtual_root__" ? base : null;

      // 1. Sibling scenarios / steps when currently viewing a scenario, step, or virtual-root group.
      if (base) {
        if (board.kind === "scenario" && base.scenarios && base.scenarios.length) {
          renderGroup("Scenarios", base.scenarios, board.id, realBase, {
            includeBase: true,
            kindClass: "doxtr-d2-pill-scenario",
          });
        } else if (board.kind === "step" && base.steps && base.steps.length) {
          renderGroup("Steps", base.steps, board.id, realBase, {
            prevNext: true,
          });
        } else if (base.id === "__virtual_root__") {
          if (base.layers && base.layers.length) {
            renderGroup("Layers", base.layers, board.id, null, {
              kindClass: "doxtr-d2-pill-layer",
            });
          }
          if (base.scenarios && base.scenarios.length) {
            renderGroup("Scenarios", base.scenarios, board.id, null, {
              kindClass: "doxtr-d2-pill-scenario",
            });
          }
          if (base.steps && base.steps.length) {
            renderGroup("Steps", base.steps, board.id, null, {
              prevNext: true,
            });
          }
        }
      }

      // 2. Child groups directly owned by the active board.
      if (board.layers && board.layers.length) {
        renderGroup("Layers", board.layers, board.id, null, {
          kindClass: "doxtr-d2-pill-layer",
          prefixIcon: "\u21B3",
        });
      }
      if (board.scenarios && board.scenarios.length) {
        renderGroup("Scenarios", board.scenarios, board.id, board, {
          includeBase: true,
          kindClass: "doxtr-d2-pill-scenario",
        });
      }
      if (board.steps && board.steps.length) {
        renderGroup("Steps", board.steps, board.id, board, {
          prevNext: true,
        });
      }
    }

    function showBoard(boardId, pushHistory) {
      if (!boardEls.has(boardId) || !boards[boardId]) return;
      if (pushHistory && boardId !== currentId) {
        history.push(boardId);
      }
      currentId = boardId;

      boardEls.forEach((el, id) => {
        if (id === boardId) {
          el.removeAttribute("hidden");
        } else {
          el.setAttribute("hidden", "");
        }
      });

      const board = boards[boardId];
      if (backBtn) {
        backBtn.disabled = history.length <= 1;
      }
      if (upBtn) {
        if (board.parent_id && boardEls.has(board.parent_id)) {
          upBtn.removeAttribute("hidden");
        } else {
          upBtn.setAttribute("hidden", "");
        }
      }

      renderBreadcrumbs(board);
      renderControls(board);
    }

    if (backBtn) {
      backBtn.addEventListener("click", () => {
        if (history.length <= 1) return;
        history.pop();
        const prevId = history[history.length - 1];
        showBoard(prevId, false);
      });
    }

    if (upBtn) {
      upBtn.addEventListener("click", () => {
        const board = boards[currentId];
        if (board && board.parent_id && boardEls.has(board.parent_id)) {
          showBoard(board.parent_id, true);
        }
      });
    }

    if (stageEl) {
      stageEl.addEventListener("click", (event) => {
        const anchor =
          event.target && typeof event.target.closest === "function"
            ? event.target.closest("a[data-d2-board]")
            : null;
        if (!anchor) return;
        const targetId = anchor.getAttribute("data-d2-board");
        if (targetId && boardEls.has(targetId)) {
          event.preventDefault();
          showBoard(targetId, true);
        }
      });
    }

    viewer.addEventListener("keydown", (event) => {
      if (
        event.target &&
        /^(INPUT|TEXTAREA|SELECT)$/i.test(event.target.tagName || "")
      ) {
        return;
      }
      if (event.key === "Escape") {
        const board = boards[currentId];
        if (board && board.parent_id && boardEls.has(board.parent_id)) {
          event.preventDefault();
          showBoard(board.parent_id, true);
        } else if (history.length > 1) {
          event.preventDefault();
          history.pop();
          showBoard(history[history.length - 1], false);
        }
        return;
      }
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        const board = boards[currentId];
        if (!board) return;
        let seq = null;
        if (board.steps && board.steps.length) {
          seq = [board.id, ...board.steps];
        } else if (
          board.kind === "step" &&
          board.base_id &&
          boards[board.base_id] &&
          boards[board.base_id].steps
        ) {
          const base = boards[board.base_id];
          seq =
            base.id === "__virtual_root__"
              ? [...base.steps]
              : [base.id, ...base.steps];
        }
        if (!seq || !seq.length) return;
        const idx = seq.indexOf(currentId);
        if (idx === -1) return;
        const nextIdx = event.key === "ArrowRight" ? idx + 1 : idx - 1;
        if (nextIdx >= 0 && nextIdx < seq.length) {
          event.preventDefault();
          showBoard(seq[nextIdx], true);
        }
      }
    });

    showBoard(initialId, false);
  }

  function boot() {
    document
      .querySelectorAll('[data-doxtr-d2-viewer="true"]')
      .forEach(initViewer);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.DoxtrD2Interactive = { initViewer, boot };
})();
