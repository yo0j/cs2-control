/* CS2 Control — frontend interactions (no external dependencies) */
(function () {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const csrfToken = () => {
    const meta = $('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  };

  /* ------------------------------------------------------------------ */
  /* Sidebar                                                             */
  /* ------------------------------------------------------------------ */
  function initSidebar() {
    const sidebar = $("#sidebar");
    const scrim = $("#sidebar-scrim");
    const toggle = $("#menu-toggle");
    if (!sidebar || !toggle) return;
    const open = () => {
      sidebar.classList.add("open");
      if (scrim) scrim.classList.add("show");
    };
    const close = () => {
      sidebar.classList.remove("open");
      if (scrim) scrim.classList.remove("show");
    };
    toggle.addEventListener("click", () => {
      sidebar.classList.contains("open") ? close() : open();
    });
    if (scrim) scrim.addEventListener("click", close);
    $$(".nav-link", sidebar).forEach((link) => link.addEventListener("click", close));
    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  /* ------------------------------------------------------------------ */
  /* Flash messages                                                      */
  /* ------------------------------------------------------------------ */
  document.addEventListener("click", (event) => {
    const close = event.target.closest(".flash-close");
    if (!close) return;
    const flash = close.closest(".flash");
    if (flash) flash.remove();
  });

  /* ------------------------------------------------------------------ */
  /* Copy buttons                                                        */
  /* ------------------------------------------------------------------ */
  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (err) {
        /* fall back below */
      }
    }
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    area.remove();
    return ok;
  }

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy], [data-copy-target]");
    if (!button) return;
    let text = button.getAttribute("data-copy") || "";
    const target = button.getAttribute("data-copy-target");
    if (!text && target) {
      const el = $(target);
      if (el) text = (el.textContent || "").trim();
    }
    if (!text) return;
    const original = button.textContent;
    const ok = await copyText(text);
    button.textContent = ok ? "Скопировано" : "Ошибка";
    window.setTimeout(() => {
      button.textContent = original;
    }, 1500);
  });

  /* ------------------------------------------------------------------ */
  /* Overlay + submits (confirm / mode switch)                           */
  /* ------------------------------------------------------------------ */
  function showOverlay(title, text) {
    const overlay = $("#overlay");
    if (!overlay) return;
    const titleEl = $("[data-overlay-title]", overlay);
    const textEl = $("[data-overlay-text]", overlay);
    if (titleEl && title) titleEl.textContent = title;
    if (textEl && text) textEl.textContent = text;
    overlay.classList.add("show");
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    const confirmText = form.getAttribute("data-confirm");
    if (confirmText && !window.confirm(confirmText)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (form.matches("[data-mode-form]")) {
      const label = form.getAttribute("data-mode-label") || "режим";
      showOverlay(
        `Переключаем режим: ${label}`,
        "Сервер будет перезапущен. Обычно это занимает 15–40 секунд — страница обновится автоматически."
      );
    } else if (form.getAttribute("data-overlay-title")) {
      const overlaySubmitter = form.getAttribute("data-overlay-submitter");
      if (overlaySubmitter && (!event.submitter || event.submitter.value !== overlaySubmitter)) {
        return;
      }
      showOverlay(
        form.getAttribute("data-overlay-title"),
        form.getAttribute("data-overlay-text") || "Сервер будет перезапущен. Обычно это занимает 15–40 секунд."
      );
    }
  });

  /* ------------------------------------------------------------------ */
  /* RCON quick commands                                                 */
  /* ------------------------------------------------------------------ */
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-command]");
    if (!button) return;
    const input = $("#rcon-command");
    if (!input) return;
    input.value = button.getAttribute("data-command") || "";
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  });

  /* ------------------------------------------------------------------ */
  /* Auto-submit filters                                                 */
  /* ------------------------------------------------------------------ */
  $$("form[data-auto-submit] select, select[data-auto-submit]").forEach((select) => {
    select.addEventListener("change", () => {
      const form = select.closest("form");
      if (form) form.submit();
    });
  });

  /* ------------------------------------------------------------------ */
  /* Team roster: exactly one captain                                    */
  /* ------------------------------------------------------------------ */
  $$(".js-captain-select").forEach((select) => {
    select.addEventListener("change", () => {
      if (select.value !== "captain") return;
      const form = select.closest("form") || document;
      $$(".js-captain-select", form).forEach((other) => {
        if (other !== select) other.value = "player";
      });
    });
  });

  /* ------------------------------------------------------------------ */
  /* User form: role presets + password generator                        */
  /* ------------------------------------------------------------------ */
  function initRolePresets() {
    const dataEl = $("#role-presets");
    const roleSelect = $("#id_role");
    if (!dataEl || !roleSelect) return;
    let presets = {};
    try {
      presets = JSON.parse(dataEl.textContent || "{}");
    } catch (err) {
      return;
    }
    const boxes = $$('input[name="permissions"]');
    const applyRole = (role) => {
      const allowed = new Set(presets[role] || []);
      boxes.forEach((box) => {
        box.checked = allowed.has(box.value);
      });
    };
    roleSelect.addEventListener("change", () => {
      if (roleSelect.value !== "custom") applyRole(roleSelect.value);
    });
    boxes.forEach((box) => {
      box.addEventListener("change", () => {
        if (roleSelect.value !== "custom") roleSelect.value = "custom";
      });
    });
    if (roleSelect.value !== "custom") applyRole(roleSelect.value);
  }

  function generatePassword(length = 16) {
    const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*-_";
    const values = new Uint32Array(length);
    if (window.crypto && window.crypto.getRandomValues) {
      window.crypto.getRandomValues(values);
    } else {
      for (let i = 0; i < length; i++) values[i] = Math.floor(Math.random() * 0xffffffff);
    }
    let out = "";
    for (let i = 0; i < length; i++) out += chars[values[i] % chars.length];
    return out;
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-generate-password]");
    if (!button) return;
    const form = button.closest("form");
    if (!form) return;
    const password = generatePassword(16);
    const primary =
      form.querySelector('input[name="password"]') || form.querySelector('input[name="new_password"]');
    const confirm =
      form.querySelector('input[name="password_confirm"]') ||
      form.querySelector('input[name="new_password_confirm"]');
    if (!primary || !confirm) return;
    primary.type = "text";
    confirm.type = "text";
    primary.value = password;
    confirm.value = password;
    const hint = $("#generated-password-hint");
    if (hint) {
      hint.textContent = `Сгенерированный пароль: ${password}`;
    }
  });

  /* ------------------------------------------------------------------ */
  /* Dashboard live polling                                             */
  /* ------------------------------------------------------------------ */
  const fmtBytes = (bytes) => {
    const value = Number(bytes || 0);
    if (!isFinite(value) || value <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    const exponent = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
    const scaled = value / Math.pow(1024, exponent);
    return `${scaled.toFixed(exponent === 0 ? 0 : 1)} ${units[exponent]}`;
  };

  const setText = (selector, value) => {
    $$(selector).forEach((el) => {
      el.textContent = value == null ? "" : String(value);
    });
  };

  const setBar = (selector, percent, color) => {
    $$(selector).forEach((el) => {
      const pct = Math.max(0, Math.min(100, Number(percent || 0)));
      el.style.width = `${pct}%`;
      if (color) {
        el.classList.remove("green", "blue", "red");
        el.classList.add(color);
      }
    });
  };

  const makeEl = (tag, attrs = {}, children = []) => {
    const el = document.createElement(tag);
    Object.entries(attrs).forEach(([key, value]) => {
      if (value === null || value === undefined) return;
      if (key === "text") el.textContent = value;
      else if (key === "className") el.className = value;
      else el.setAttribute(key, value);
    });
    (Array.isArray(children) ? children : [children]).forEach((child) => {
      if (child === null || child === undefined) return;
      if (typeof child === "string") el.appendChild(document.createTextNode(child));
      else el.appendChild(child);
    });
    return el;
  };

  const makeHidden = (name, value) => makeEl("input", { type: "hidden", name, value });

  const makeActionForm = (action, userid, label, className, confirmText) => {
    const form = makeEl("form", {
      method: "post",
      action: "/players/action/",
      className: "inline-form",
      "data-confirm": confirmText,
    });
    form.appendChild(makeHidden("csrfmiddlewaretoken", csrfToken()));
    form.appendChild(makeHidden("action", action));
    form.appendChild(makeHidden("userid", String(userid)));
    form.appendChild(makeEl("button", { type: "submit", className: `btn ${className} btn-sm`, text: label }));
    return form;
  };

  function renderPlayers(players, errorText, serverActive, canManage) {
    const tbody = $("#players-tbody");
    const wrap = $("#players-wrap");
    const empty = $("#players-empty");
    if (!tbody || !wrap || !empty) return;
    const list = players && Array.isArray(players.players) ? players.players : [];
    tbody.textContent = "";
    if (!list.length) {
      wrap.classList.add("hidden");
      empty.classList.remove("hidden");
      const strong = $("strong", empty);
      const span = $("span", empty);
      if (strong) strong.textContent = serverActive ? "На сервере пока нет игроков" : "Сервер остановлен";
      if (span) {
        span.textContent =
          errorText || (serverActive ? "Как только кто-то подключится, он появится здесь." : "Запусти сервис или переключи режим.");
      }
      return;
    }
    wrap.classList.remove("hidden");
    empty.classList.add("hidden");
    list.forEach((player) => {
      const tr = document.createElement("tr");
      tr.appendChild(makeEl("td", { className: "mono", text: player.userid }));
      tr.appendChild(makeEl("td", { className: "player-name", text: player.name || "—" }));
      tr.appendChild(makeEl("td", { className: "mono muted", text: player.time || "—" }));
      tr.appendChild(makeEl("td", { className: "mono", text: player.ping != null ? String(player.ping) : "—" }));
      const stateCell = document.createElement("td");
      stateCell.appendChild(
        makeEl("span", { className: "badge green", text: player.state || "active" })
      );
      tr.appendChild(stateCell);
      tr.appendChild(makeEl("td", { className: "mono muted", text: player.adr || "—" }));
      if (canManage) {
        const actions = makeEl("td", { className: "actions" });
        actions.appendChild(
          makeActionForm(
            "kick",
            player.userid,
            "Кик",
            "btn-ghost",
            `Кикнуть игрока ${player.name || player.userid}?`
          )
        );
        actions.appendChild(document.createTextNode(" "));
        actions.appendChild(
          makeActionForm(
            "ban",
            player.userid,
            "Бан",
            "btn-danger",
            `Забанить игрока ${player.name || player.userid} навсегда?`
          )
        );
        tr.appendChild(actions);
      }
      tbody.appendChild(tr);
    });
  }

  async function refreshDashboard() {
    const root = $("#dashboard-root");
    if (!root) return;
    const url = root.getAttribute("data-status-url");
    if (!url) return;
    let response;
    try {
      response = await fetch(url, {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
        cache: "no-store",
      });
    } catch (err) {
      return;
    }
    if (!response.ok) return;
    let data;
    try {
      data = await response.json();
    } catch (err) {
      return;
    }
    const active = data.service === "active";
    setText('[data-field="service-label"]', active ? "онлайн" : data.service || "неизвестно");
    $$('[data-field="service-dot"]').forEach((dot) => {
      dot.classList.toggle("green", active);
      dot.classList.toggle("red", !active);
      dot.classList.toggle("pulse", active);
    });
    setText('[data-field="mode"]', data.mode || "—");
    setText('[data-field="restarts"]', String(data.restarts ?? 0));

    const server = data.server;
    if (server) {
      setText('[data-field="server-name"]', server.name || "—");
      setText('[data-field="server-map"]', server.map || "—");
      setText('[data-field="server-players"]', `${server.players ?? 0}/${server.maxplayers ?? 0}`);
      setText('[data-field="server-bots"]', String(server.bots ?? 0));
    } else {
      setText('[data-field="server-name"]', "Сервер недоступен");
      setText('[data-field="server-map"]', "—");
      setText('[data-field="server-players"]', "0/0");
      setText('[data-field="server-bots"]', "0");
    }

    const metrics = data.metrics;
    if (metrics) {
      const cpu = Number(metrics.cpu_percent ?? 0);
      setText('[data-field="cpu-percent"]', `${cpu.toFixed(1)}%`);
      setText(
        '[data-field="cpu-sub"]',
        `${metrics.cpu_count || "?"} ядер · load ${(metrics.load || []).join(" / ")}`
      );
      setBar('[data-field="cpu-bar"]', cpu, cpu >= 85 ? "red" : "");

      const mem = metrics.memory || {};
      const memPct = Number(mem.percent ?? 0);
      setText('[data-field="mem-percent"]', `${memPct.toFixed(1)}%`);
      setText('[data-field="mem-sub"]', `${fmtBytes(mem.used)} из ${fmtBytes(mem.total)}`);
      setBar('[data-field="mem-bar"]', memPct, memPct >= 85 ? "red" : "blue");

      const disk = metrics.disk || {};
      const diskPct = Number(disk.percent ?? 0);
      setText('[data-field="disk-percent"]', `${diskPct.toFixed(1)}%`);
      setText('[data-field="disk-sub"]', `свободно ${fmtBytes(disk.free)} из ${fmtBytes(disk.total)}`);
      setBar('[data-field="disk-bar"]', diskPct, diskPct >= 85 ? "red" : "green");

      setText('[data-field="uptime"]', metrics.uptime_human || "—");
      setText('[data-field="service-state"]', active ? "active" : data.service || "unknown");
    }

    renderPlayers(data.players, data.players_error, active, root.getAttribute("data-can-manage") === "1");
    setText("#meta-list", data.meta_list || "нет данных");
    setText("#css-plugins", data.css_plugins || "нет данных");
  }

  function initDashboard() {
    const root = $("#dashboard-root");
    if (!root) return;
    window.setInterval(() => {
      if (document.visibilityState === "visible") refreshDashboard();
    }, 8000);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") refreshDashboard();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initSidebar();
    initRolePresets();
    initDashboard();
  });
})();
