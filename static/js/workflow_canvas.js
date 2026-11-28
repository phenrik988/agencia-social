/* Canvas da Fábrica de Vídeos: sem dependências e sem re-render durante polling. */
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const STATE_LABELS = {
    pendente: "Aguardando",
    concluido: "Concluído",
    processando: "Processando",
    erro: "Falhou",
    pronto: "Pronto",
  };

  function init(root) {
    if (!root || root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";

    const shell = root.closest(".workflow-shell");
    const viewport = root.querySelector("[data-viewport]");
    const world = root.querySelector("[data-world]");
    const svg = root.querySelector("[data-edges]");
    const nodes = Array.from(root.querySelectorAll("[data-node]"));
    const zoomLabel = root.querySelector("[data-zoom-label]");
    const defaultPositions = [
      { x: 90, y: 290 },
      { x: 440, y: 95 },
      { x: 790, y: 330 },
      { x: 1135, y: 100 },
      { x: 1490, y: 310 },
    ];
    let positions = loadPositions();
    let scale = 1;
    let pan = { x: 0, y: 0 };
    let suppressClick = false;
    let pollTimer = null;

    const paths = nodes.slice(1).map(() => {
      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("class", "workflow-edge");
      svg.appendChild(path);
      return path;
    });

    function loadPositions() {
      try {
        const saved = JSON.parse(localStorage.getItem(root.dataset.storageKey));
        if (
          Array.isArray(saved) &&
          saved.length === nodes.length &&
          saved.every((point) => Number.isFinite(point.x) && Number.isFinite(point.y))
        ) {
          return saved;
        }
      } catch (_) {
        // Storage bloqueado ou JSON antigo: usa o layout padrão.
      }
      return defaultPositions.map((point) => ({ ...point }));
    }

    function savePositions() {
      try {
        localStorage.setItem(root.dataset.storageKey, JSON.stringify(positions));
      } catch (_) {
        // A organização continua na sessão mesmo sem persistência.
      }
    }

    function drawEdges() {
      paths.forEach((path, index) => {
        const source = positions[index];
        const target = positions[index + 1];
        const x1 = source.x + nodes[index].offsetWidth;
        const y1 = source.y + nodes[index].offsetHeight / 2;
        const x2 = target.x;
        const y2 = target.y + nodes[index + 1].offsetHeight / 2;
        const curve = Math.max(80, Math.abs(x2 - x1) * 0.45);
        path.setAttribute("d", `M ${x1} ${y1} C ${x1 + curve} ${y1}, ${x2 - curve} ${y2}, ${x2} ${y2}`);
        const sourceState = nodes[index].dataset.state;
        const targetState = nodes[index + 1].dataset.state;
        path.classList.toggle("active", sourceState === "concluido");
        path.classList.toggle("processing", targetState === "processando");
      });
    }

    function drawCamera() {
      world.style.transform = `translate(${pan.x}px, ${pan.y}px) scale(${scale})`;
      viewport.style.backgroundPosition = `${pan.x}px ${pan.y}px`;
      zoomLabel.textContent = `${Math.round(scale * 100)}%`;
    }

    function draw() {
      drawCamera();
      nodes.forEach((node, index) => {
        node.style.transform = `translate(${positions[index].x}px, ${positions[index].y}px)`;
      });
      drawEdges();
    }

    function fit() {
      const width = viewport.clientWidth;
      const height = viewport.clientHeight;
      const minX = Math.min(...defaultPositions.map((point) => point.x));
      const minY = Math.min(...defaultPositions.map((point) => point.y));
      const maxX = Math.max(...defaultPositions.map((point, index) => point.x + nodes[index].offsetWidth));
      const maxY = Math.max(...defaultPositions.map((point, index) => point.y + nodes[index].offsetHeight));
      const contentWidth = maxX - minX + 140;
      const contentHeight = maxY - minY + 150;
      scale = Math.max(0.45, Math.min(1, (width - 60) / contentWidth, (height - 80) / contentHeight));
      pan = {
        x: (width - contentWidth * scale) / 2 + (70 - minX) * scale,
        y: (height - contentHeight * scale) / 2 + (70 - minY) * scale,
      };
      draw();
    }

    function zoomAt(nextScale, clientX, clientY) {
      const clamped = Math.max(0.2, Math.min(1.8, nextScale));
      if (clamped === scale) return;
      const bounds = viewport.getBoundingClientRect();
      const x = (clientX ?? bounds.left + bounds.width / 2) - bounds.left;
      const y = (clientY ?? bounds.top + bounds.height / 2) - bounds.top;
      pan = {
        x: x - ((x - pan.x) / scale) * clamped,
        y: y - ((y - pan.y) / scale) * clamped,
      };
      scale = clamped;
      drawCamera();
    }

    function setStage(number, state, detail) {
      const node = nodes[number - 1];
      if (!node) return;
      node.dataset.state = state;
      node.querySelector("[data-node-status]").textContent = STATE_LABELS[state] || state;
      if (detail) node.querySelector("[data-node-detail]").textContent = detail;
      drawEdges();
    }

    const drawer = shell.querySelector("[data-drawer]");
    const drawerTitle = shell.querySelector("[data-drawer-title]");
    const panels = Array.from(shell.querySelectorAll("[data-panel]"));

    function closeDrawer() {
      shell.classList.remove("drawer-open");
      drawer.setAttribute("aria-hidden", "true");
    }

    function openDrawer(stage) {
      const jobsPanel = shell.querySelector("[data-jobs-panel]");
      if (jobsPanel) jobsPanel.hidden = true;
      panels.forEach((panel) => {
        panel.hidden = panel.dataset.panel !== String(stage);
      });
      drawerTitle.textContent = nodes[stage - 1].querySelector(".workflow-node-copy strong").textContent;
      shell.classList.add("drawer-open");
      drawer.setAttribute("aria-hidden", "false");
      shell.querySelector("button[data-close-drawer]").focus();
    }

    nodes.forEach((node, index) => {
      let drag = null;
      node.addEventListener("pointerdown", (event) => {
        if (event.button !== 0) return;
        event.stopPropagation();
        node.focus();
        drag = {
          pointerId: event.pointerId,
          startX: event.clientX,
          startY: event.clientY,
          originX: positions[index].x,
          originY: positions[index].y,
          moved: false,
        };
        node.setPointerCapture(event.pointerId);
      });
      node.addEventListener("pointermove", (event) => {
        if (!drag || drag.pointerId !== event.pointerId) return;
        const dx = (event.clientX - drag.startX) / scale;
        const dy = (event.clientY - drag.startY) / scale;
        if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
        if (!drag.moved) return;
        positions[index] = { x: drag.originX + dx, y: drag.originY + dy };
        draw();
      });
      node.addEventListener("pointerup", (event) => {
        if (!drag) return;
        suppressClick = drag.moved;
        if (drag.moved) savePositions();
        drag = null;
        if (node.hasPointerCapture(event.pointerId)) node.releasePointerCapture(event.pointerId);
      });
      node.addEventListener("pointercancel", () => {
        drag = null;
      });
      node.addEventListener("click", (event) => {
        if (suppressClick) {
          suppressClick = false;
          event.preventDefault();
          return;
        }
        openDrawer(index + 1);
      });
    });

    let panDrag = null;
    viewport.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("button")) return;
      panDrag = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, panX: pan.x, panY: pan.y };
      viewport.setPointerCapture(event.pointerId);
    });
    viewport.addEventListener("pointermove", (event) => {
      if (!panDrag || panDrag.pointerId !== event.pointerId) return;
      pan = {
        x: panDrag.panX + event.clientX - panDrag.x,
        y: panDrag.panY + event.clientY - panDrag.y,
      };
      draw();
    });
    viewport.addEventListener("pointerup", () => {
      panDrag = null;
    });
    viewport.addEventListener("pointercancel", () => {
      panDrag = null;
    });
    viewport.addEventListener(
      "wheel",
      (event) => {
        // Normalize wheel units before the first layout read (Firefox reports lines).
        const mode = event.deltaMode;
        const unit = mode === 1 ? 40 : mode === 2 ? viewport.clientHeight : 1;
        const delta = Math.max(-240, Math.min(240, event.deltaY * unit));
        if (delta === 0) return;
        event.preventDefault();
        zoomAt(scale * Math.exp(-delta * 0.001), event.clientX, event.clientY);
      },
      { passive: false },
    );

    root.querySelector("[data-zoom-in]").addEventListener("click", () => zoomAt(scale * 1.15));
    root.querySelector("[data-zoom-out]").addEventListener("click", () => zoomAt(scale / 1.15));
    root.querySelector("[data-reset]").addEventListener("click", () => {
      positions = defaultPositions.map((point) => ({ ...point }));
      savePositions();
      fit();
    });
    shell.querySelectorAll("[data-close-drawer]").forEach((button) => button.addEventListener("click", closeDrawer));
    const jobsToggle = shell.querySelector("[data-jobs-toggle]");
    const jobsPanel = shell.querySelector("[data-jobs-panel]");
    if (jobsToggle && jobsPanel) {
      jobsToggle.addEventListener("click", () => {
        jobsPanel.hidden = !jobsPanel.hidden;
      });
      shell.querySelector("[data-jobs-close]").addEventListener("click", () => {
        jobsPanel.hidden = true;
      });
    }
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && shell.classList.contains("drawer-open")) closeDrawer();
      if (event.key === "Escape" && jobsPanel) jobsPanel.hidden = true;
    });
    if (window.ResizeObserver) new ResizeObserver(draw).observe(viewport);

    const form = root.closest("form[data-new-workflow-form]");
    if (form) {
      const perfil = form.elements.namedItem("perfil");
      const planilha = form.elements.namedItem("planilha");
      const avatar = form.elements.namedItem("avatar");
      const voz = form.elements.namedItem("voz");
      const estilo = form.elements.namedItem("estilo");

      function refreshNewJob() {
        const inputDone = Boolean(perfil.value && planilha.files.length);
        const assetsDone = Boolean(avatar.value.trim() && voz.value.trim() && estilo.value.trim());
        setStage(1, inputDone ? "concluido" : "pendente", inputDone ? planilha.files[0].name : "Planilha e perfil");
        setStage(2, assetsDone ? "concluido" : "pendente", assetsDone ? `${avatar.value} · ${voz.value}` : "Avatar, voz, estilo e prompts");
        setStage(3, inputDone && assetsDone ? "pronto" : "pendente");
        shell.querySelector("[data-selected-file]").textContent = planilha.files.length
          ? planilha.files[0].name
          : "Nenhum arquivo selecionado.";
      }

      form.addEventListener("input", refreshNewJob);
      form.addEventListener("change", refreshNewJob);
      form.addEventListener("submit", (event) => {
        if (!perfil.value || !planilha.files.length) {
          event.preventDefault();
          openDrawer(1);
          (perfil.value ? planilha : perfil).focus();
          return;
        }
        if (!avatar.value.trim() || !voz.value.trim() || !estilo.value.trim()) {
          event.preventDefault();
          openDrawer(2);
          const firstMissing = [avatar, voz, estilo].find((field) => !field.value.trim());
          firstMissing.focus();
          return;
        }
        setStage(3, "processando", "Validando dados");
      });
      refreshNewJob();
    }

    async function refreshStatus() {
      if (document.visibilityState === "hidden") return;
      try {
        const response = await fetch(root.dataset.statusUrl, {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
          cache: "no-store",
        });
        if (!response.ok) return;
        const data = await response.json();
        data.etapas.forEach((etapa) => setStage(etapa.numero, etapa.estado, etapa.detalhe));
        shell.querySelector("[data-total-bar]").style.width = `${data.progresso}%`;
        shell.querySelector("[data-total-label]").textContent = `${data.progresso}%`;
        shell.querySelector("[data-lote-status]").textContent = data.status_label;
        shell.querySelector("[data-gpu-instance]").textContent = data.gpu_instance_id || "Aguardando instância";
        const loteError = shell.querySelector("[data-lote-error]");
        loteError.hidden = !data.erro;
        loteError.textContent = data.erro || "";

        data.itens.forEach((item) => {
          const row = shell.querySelector(`[data-item-id="${item.id}"]`);
          if (!row) return;
          row.querySelector("[data-item-status]").textContent = item.status_label;
          row.querySelector("[data-item-progress]").textContent = `${item.progresso}%`;
          row.querySelector("[data-item-bar]").style.width = `${item.progresso}%`;
          const error = row.querySelector("[data-item-error]");
          error.hidden = !item.erro;
          error.textContent = item.erro || "";
          const download = row.querySelector("[data-item-download]");
          const library = row.querySelector("[data-item-library]");
          download.hidden = !item.download_url;
          library.hidden = !item.biblioteca_url;
          if (item.download_url) download.href = item.download_url;
          if (item.biblioteca_url) library.href = item.biblioteca_url;
        });
        if (["concluido", "concluido_com_erros", "falhou"].includes(data.status) && pollTimer) {
          clearInterval(pollTimer);
          pollTimer = null;
        }
      } catch (_) {
        // Falha temporária de rede: mantém o último estado e tenta no próximo ciclo.
      }
    }

    fit();
    if (root.dataset.statusUrl) pollTimer = window.setInterval(refreshStatus, 5000);
  }

  window.WorkflowCanvas = { init };
})();
