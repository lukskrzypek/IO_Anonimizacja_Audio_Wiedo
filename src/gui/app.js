(() => {
  const L = window.GuiLogic;
  const TOTAL_DURATION_MS = 60000;
  const POLL_INTERVAL_MS = 600;
  const NET_RETRY_MS = 2000;
  const NET_RETRY_MAX = 5;
  const JOB_STATUSES = ["queued", "running", "review", "published", "rejected", "error"];
  const DET_STATUSES = ["auto", "manual", "approved", "rejected"];

  const state = {
    i18n: {},
    session: null, // token tylko w pamięci skryptu, nigdzie nie zapisywany
    jobId: null,
    selectedFile: null,
    detections: [],
    activeTab: "pending",
    currentTimeMs: 0,
    selectedDetId: null,
    playTimer: null,
    pollTimeout: null,
    pollRun: 0,
  };

  const $ = (id) => document.getElementById(id);

  // ---- teksty ------------------------------------------------------------------------------
  async function loadTranslations() {
    const res = await fetch("/static/i18n_pl.json");
    state.i18n = await res.json();
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      if (state.i18n[key]) node.textContent = state.i18n[key];
    });
  }

  function t(key, params) {
    const template = state.i18n[key] || key;
    return params ? L.format(template, params) : template;
  }

  function formatTime(ms) {
    const totalSec = ms / 1000;
    const mins = Math.floor(totalSec / 60);
    const secs = (totalSec % 60).toFixed(1).padStart(4, "0");
    return `${String(mins).padStart(2, "0")}:${secs}`;
  }

  function formatBytes(bytes) {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  // ---- budowanie DOM przez createElement (dane z API i od użytkownika tylko przez textContent) -----
  function el(tag, opts = {}, children = []) {
    const node = document.createElement(tag);
    if (opts.className) node.className = opts.className;
    if (opts.text !== undefined) node.textContent = String(opts.text);
    if (opts.attrs) {
      Object.entries(opts.attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
    }
    children.forEach((c) => node.appendChild(c));
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  // ---- komunikaty ---------------------------------------------------------------------------
  function showGlobalStatus(text, isError = false) {
    const banner = $("global-status");
    banner.textContent = text;
    banner.classList.toggle("status-banner-error", isError);
    banner.hidden = false;
  }

  function setFieldError(controls, errorBoxId, message) {
    const box = $(errorBoxId);
    const list = controls ? (Array.isArray(controls) ? controls : [controls]) : [];
    if (message) {
      box.textContent = message;
      box.hidden = false;
      list.forEach((c) => {
        c.setAttribute("aria-invalid", "true");
        const base = (c.dataset.baseDescribedby || "").split(" ").filter(Boolean);
        if (!base.includes(errorBoxId)) base.push(errorBoxId);
        c.setAttribute("aria-describedby", base.join(" "));
      });
    } else {
      box.textContent = "";
      box.hidden = true;
      list.forEach((c) => c.removeAttribute("aria-invalid"));
      list.forEach((c) => {
        if (c.dataset.baseDescribedby) c.setAttribute("aria-describedby", c.dataset.baseDescribedby);
        else c.removeAttribute("aria-describedby");
      });
    }
  }

  function scopeBoxes() {
    return Array.from(document.querySelectorAll('input[name="scope"]'));
  }

  // ---- warstwa HTTP: Bearer w każdym żądaniu, 401 => logowanie --------------------------------
  async function api(path, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (state.session && state.session.token) {
      headers.Authorization = `Bearer ${state.session.token}`;
    }
    const res = await fetch(path, Object.assign({}, options, { headers }));
    if (res.status === 401 && state.session) {
      resetToLogin(t("err_session_expired"));
    }
    return res;
  }

  async function readJson(res) {
    try {
      return await res.json();
    } catch (err) {
      return null;
    }
  }

  function serverMessage(data, fallbackKey) {
    if (data && typeof data.message_pl === "string" && data.message_pl) return data.message_pl;
    return t(fallbackKey);
  }

  function stopTimers() {
    if (state.playTimer) clearInterval(state.playTimer);
    state.playTimer = null;
    stopPolling();
  }

  function resetToLogin(message) {
    stopTimers();
    state.session = null;
    state.jobId = null;
    state.selectedFile = null;
    state.detections = [];
    state.selectedDetId = null;
    $("input-password").value = "";
    $("input-totp").value = "";
    $("job-config-form").reset();
    resetJobUI();
    renderAll();
    renderReport(null);
    if (restoreDialog.open) restoreDialog.close();
    $("global-status").hidden = true;
    $("app-screen").hidden = true;
    $("login-screen").hidden = false;
    const box = $("login-error");
    if (message) {
      box.textContent = message;
      box.hidden = false;
    } else {
      box.hidden = true;
    }
    $("input-login").focus();
  }

  // ---- walidacja formularza (reguły w logic.js, teksty w i18n) -------------------------------
  function validateFile(file, required) {
    const result = required ? L.validateFileRequired(file) : L.validateFileInfo(file);
    setFieldError($("input-file"), "file-error", result.ok ? "" : t(result.key, result.params));
    return result.ok;
  }

  function validateRetention() {
    const result = L.validateRetentionValue($("input-retention").value);
    setFieldError($("input-retention"), "retention-error", result.ok ? "" : t(result.key));
    return result.ok;
  }

  function validateScope() {
    const checked = scopeBoxes().filter((cb) => cb.checked);
    const result = L.validateScopeList(checked);
    setFieldError(scopeBoxes(), "scope-error", result.ok ? "" : t(result.key));
    return result.ok;
  }

  // ---- status zadania -------------------------------------------------------------------------
  function updateJobProgressUI(status, progress) {
    const pct = L.clampPercent(progress);
    const key = JOB_STATUSES.includes(status) ? `job_status_${status}` : "job_status_unknown";
    $("job-status-text").textContent = t(key, { pct });
    $("job-progress-percent").textContent = `${pct}%`;
    const bar = $("job-progress-bar");
    bar.value = pct;
    bar.textContent = `${pct}%`;
  }

  function resetJobUI() {
    $("job-status-text").textContent = t("job_status_none");
    $("job-progress-percent").textContent = "0%";
    $("job-progress-bar").value = 0;
    $("btn-retry-poll").hidden = true;
    $("btn-anonymize").disabled = false;
    renderWarnings([]);
    $("current-file-label").textContent = t("file_none_selected");
    $("preview-file-caption").textContent = t("preview_caption_none");
    setFieldError($("input-file"), "file-error", "");
    setFieldError($("input-retention"), "retention-error", "");
    setFieldError(scopeBoxes(), "scope-error", "");
    $("form-error-summary").hidden = true;
  }

  function renderWarnings(codes) {
    const box = $("job-warnings");
    const list = $("job-warnings-list");
    clear(list);
    const entries = L.warningEntries(codes);
    entries.forEach((e) => list.appendChild(el("li", { text: t(e.key, { code: e.code }) })));
    box.hidden = entries.length === 0;
  }

  function stopPolling() {
    state.pollRun += 1; // unieważnia trwające odpytywanie
    if (state.pollTimeout) clearTimeout(state.pollTimeout);
    state.pollTimeout = null;
  }

  function startJobPolling(jobId) {
    stopPolling();
    const run = state.pollRun;
    const submitBtn = $("btn-anonymize");
    const retryBtn = $("btn-retry-poll");
    submitBtn.disabled = true;
    retryBtn.hidden = true;
    let netFailures = 0;

    const finishWithError = (key) => {
      submitBtn.disabled = false;
      retryBtn.hidden = false;
      showGlobalStatus(t(key), true);
    };

    const schedule = (ms) => {
      state.pollTimeout = setTimeout(pollOnce, ms);
    };

    async function pollOnce() {
      if (run !== state.pollRun) return;
      let res;
      try {
        res = await api(`/jobs/${encodeURIComponent(jobId)}`);
      } catch (err) {
        if (run !== state.pollRun) return;
        netFailures += 1;
        if (netFailures > NET_RETRY_MAX) {
          finishWithError("err_poll_network");
          return;
        }
        showGlobalStatus(t("status_msg_net_retry", { n: netFailures, max: NET_RETRY_MAX }), true);
        schedule(NET_RETRY_MS);
        return;
      }
      if (run !== state.pollRun) return;
      if (!res.ok) {
        if (res.status !== 401) finishWithError("err_poll_failed");
        return;
      }
      netFailures = 0;
      const data = await readJson(res);
      if (run !== state.pollRun) return;
      if (!data) {
        finishWithError("err_poll_failed");
        return;
      }
      updateJobProgressUI(data.status, data.progress);
      renderWarnings(data.warnings);

      if (!L.isPollingDone(data.status)) {
        schedule(POLL_INTERVAL_MS);
        return;
      }
      submitBtn.disabled = false;
      if (data.status === "error") {
        showGlobalStatus(t("status_msg_job_error"), true);
      } else if (data.status === "review") {
        await Promise.all([fetchDetections(), fetchReport()]);
        showGlobalStatus(t("status_msg_anonymized"));
      } else if (data.status === "published") {
        showGlobalStatus(t("status_msg_published"));
      } else {
        showGlobalStatus(t("status_msg_rejected"));
      }
    }

    pollOnce();
  }

  $("btn-retry-poll").addEventListener("click", () => {
    if (state.jobId) startJobPolling(state.jobId);
  });

  // ---- logowanie / wylogowanie ------------------------------------------------------------------
  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = $("login-error");
    errBox.hidden = true;

    const login = $("input-login").value.trim();
    const password = $("input-password").value;
    const totp_code = $("input-totp").value.trim();

    let res;
    try {
      res = await fetch("/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ login, password, totp_code }),
      });
    } catch (err) {
      errBox.textContent = t("err_login_network");
      errBox.hidden = false;
      return;
    }
    const data = await readJson(res);
    if (!res.ok || !data || !data.token) {
      errBox.textContent = serverMessage(data, "err_login_generic");
      errBox.hidden = false;
      return;
    }

    $("input-password").value = "";
    $("input-totp").value = "";
    state.session = data;
    enterWorkspace();
  });

  async function enterWorkspace() {
    $("login-screen").hidden = true;
    $("app-screen").hidden = false;
    $("user-info").textContent = `${t("user_badge_prefix")} ${state.session.user} (${state.session.role})`;
    $("btn-restore").disabled = state.session.role !== "authorized";
    resetJobUI();
    renderAll();
    renderReport(null);
    $("input-file").focus();
  }

  $("btn-logout").addEventListener("click", async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } catch (err) {
      // brak sieci: sesję i tak kasujemy lokalnie
    }
    if (state.session) resetToLogin("");
    const box = $("login-error");
    box.textContent = t("status_msg_logged_out");
    box.hidden = false;
  });

  // ---- dane zadania -------------------------------------------------------------------------------
  async function fetchDetections() {
    if (!state.jobId) return;
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/detections`);
      if (!res.ok) {
        showGlobalStatus(t("err_action_failed"), true);
        return;
      }
      const data = await readJson(res);
      state.detections = Array.isArray(data) ? data : [];
      renderAll();
    } catch (err) {
      showGlobalStatus(t("err_network"), true);
    }
  }

  function renderReport(report) {
    const container = $("report-stats");
    clear(container);
    $("report-empty").hidden = !!report;
    if (!report) return;
    const items = [
      ["report_file", report.file],
      ["report_faces", report.faces],
      ["report_plates", report.plates],
      ["report_text", report.text],
      ["report_speech", report.speech],
      ["report_total", report.anonymized_total],
    ];
    items.forEach(([key, val]) => {
      container.appendChild(
        el("div", { className: "report-card" }, [
          el("dt", { text: t(key) }),
          el("dd", { text: val === undefined || val === null ? "" : val }),
        ])
      );
    });
  }

  async function fetchReport() {
    if (!state.jobId) return;
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/report`);
      if (!res.ok) {
        showGlobalStatus(t("err_action_failed"), true);
        return;
      }
      renderReport(await readJson(res));
    } catch (err) {
      showGlobalStatus(t("err_network"), true);
    }
  }

  // ---- formularz zadania ----------------------------------------------------------------------------
  $("input-file").addEventListener("change", (e) => {
    const file = e.target.files[0] || null;
    state.selectedFile = file;
    const isValid = validateFile(file, false);

    if (file) {
      $("current-file-label").textContent = `${file.name} (${formatBytes(file.size)})`;
      if (isValid) $("preview-file-caption").textContent = t("preview_caption_file", { name: file.name });
    } else {
      $("current-file-label").textContent = t("file_none_selected");
      $("preview-file-caption").textContent = t("preview_caption_none");
    }
  });

  $("input-retention").addEventListener("input", validateRetention);
  scopeBoxes().forEach((cb) => cb.addEventListener("change", validateScope));

  $("job-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const summaryBox = $("form-error-summary");
    summaryBox.hidden = true;

    const okFile = validateFile(state.selectedFile, true);
    const okScope = validateScope();
    const okRetention = validateRetention();
    const language = $("input-language").value;
    const okLanguage = L.validateLanguage(language);

    if (!okFile || !okScope || !okRetention || !okLanguage) {
      summaryBox.textContent = t(okLanguage ? "err_form_summary" : "err_language");
      summaryBox.hidden = false;
      if (!okFile) $("input-file").focus();
      else if (!okScope) $("scope-face").focus();
      else if (!okRetention) $("input-retention").focus();
      else $("input-language").focus();
      return;
    }

    const config = {
      scope: scopeBoxes().filter((cb) => cb.checked).map((cb) => cb.value),
      voice_mode: document.querySelector('input[name="voice_mode"]:checked').value,
      retention_days: parseInt($("input-retention").value, 10),
      language,
    };

    const formData = new FormData();
    formData.append("config", JSON.stringify(config));
    formData.append("file", state.selectedFile);

    const submitBtn = $("btn-anonymize");
    submitBtn.disabled = true;
    let res;
    try {
      res = await api("/jobs", { method: "POST", body: formData });
    } catch (err) {
      submitBtn.disabled = false;
      summaryBox.textContent = t("err_network");
      summaryBox.hidden = false;
      showGlobalStatus(t("err_network"), true);
      return;
    }
    const data = await readJson(res);
    if (!res.ok || !data || typeof data.job_id !== "string") {
      submitBtn.disabled = false;
      if (res.status === 401) return;
      const msg = serverMessage(data, "err_job_config");
      summaryBox.textContent = msg;
      summaryBox.hidden = false;
      showGlobalStatus(msg, true);
      return;
    }

    state.jobId = data.job_id;
    state.detections = [];
    state.selectedDetId = null;
    renderAll();
    renderReport(null);
    renderWarnings([]);
    updateJobProgressUI("queued", 0);
    showGlobalStatus(t("status_msg_job_started"));
    startJobPolling(state.jobId);
  });

  // ---- podgląd i oś czasu -----------------------------------------------------------------------------
  const slider = $("timeline-slider");
  slider.addEventListener("input", (e) => {
    state.currentTimeMs = parseInt(e.target.value, 10);
    renderPreviewAndTimeline();
  });

  $("btn-play-pause").addEventListener("click", () => {
    if (state.playTimer) {
      clearInterval(state.playTimer);
      state.playTimer = null;
      return;
    }
    state.playTimer = setInterval(() => {
      state.currentTimeMs = (state.currentTimeMs + 500) % TOTAL_DURATION_MS;
      slider.value = state.currentTimeMs;
      renderPreviewAndTimeline();
    }, 500);
  });

  $("btn-add-manual").addEventListener("click", async () => {
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }
    const payload = {
      type: "face",
      start_ms: state.currentTimeMs,
      end_ms: Math.min(state.currentTimeMs + 4000, TOTAL_DURATION_MS),
      bbox: [0.42, 0.35, 0.12, 0.16],
      label: null,
    };
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/detections`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await readJson(res);
      if (!res.ok) {
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return;
      }
      state.detections.push(data);
      state.selectedDetId = data.id;
      renderAll();
      showGlobalStatus(t("status_msg_manual_added"));
    } catch (err) {
      showGlobalStatus(t("err_network"), true);
    }
  });

  // ---- zakładki: strzałki, Home, End -------------------------------------------------------------------
  const tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
  tabButtons.forEach((btn, idx) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.filter));
    btn.addEventListener("keydown", (e) => {
      const next = L.nextTabIndex(e.key, idx, tabButtons.length);
      if (next === null) return;
      e.preventDefault();
      tabButtons[next].focus();
      switchTab(tabButtons[next].dataset.filter);
    });
  });

  function switchTab(filter) {
    state.activeTab = filter;
    tabButtons.forEach((b) => {
      const isActive = b.dataset.filter === filter;
      b.classList.toggle("active", isActive);
      b.setAttribute("aria-selected", String(isActive));
      b.setAttribute("tabindex", isActive ? "0" : "-1");
    });
    renderDetectionList();
  }

  async function updateDetectionStatus(detId, newStatus) {
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/detections/${encodeURIComponent(detId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      const data = await readJson(res);
      if (!res.ok) {
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return;
      }
      const idx = state.detections.findIndex((d) => d.id === detId);
      if (idx !== -1) state.detections[idx] = data;
      renderAll();
    } catch (err) {
      showGlobalStatus(t("err_network"), true);
    }
  }

  // ---- zatwierdzenie / odrzucenie zadania (potwierdza API) ---------------------------------------------------
  async function finishJob(action, successKey) {
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/${action}`, { method: "POST" });
      const data = await readJson(res);
      if (!res.ok) {
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return;
      }
      updateJobProgressUI(data && data.status ? data.status : action === "approve" ? "published" : "rejected", 100);
      showGlobalStatus(t(successKey));
    } catch (err) {
      showGlobalStatus(t("err_network"), true);
    }
  }

  $("btn-approve-job").addEventListener("click", () => finishJob("approve", "status_msg_published"));
  $("btn-reject-job").addEventListener("click", () => finishJob("reject", "status_msg_rejected"));

  // ---- odzyskanie oryginału --------------------------------------------------------------------------------------
  const restoreDialog = $("restore-dialog");
  $("btn-restore").addEventListener("click", () => {
    $("restore-error").hidden = true;
    $("restore-totp").value = "";
    restoreDialog.showModal();
  });

  $("btn-cancel-restore").addEventListener("click", () => restoreDialog.close());

  $("restore-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = $("restore-error");
    const showErr = (text) => {
      errBox.textContent = text;
      errBox.hidden = false;
    };
    errBox.hidden = true;

    if (!state.jobId) {
      showErr(t("err_no_job"));
      return;
    }
    const totp_code = $("restore-totp").value.trim();
    let res;
    try {
      res = await api(`/jobs/${encodeURIComponent(state.jobId)}/restore`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ totp_code }),
      });
    } catch (err) {
      showErr(t("err_restore_network"));
      return;
    }
    if (res.status === 401) return; // resetToLogin już pokazał komunikat
    const data = await readJson(res);
    if (!res.ok) {
      showErr(t(L.classifyRestoreError(res.status, data && data.code)));
      return;
    }
    if (!L.isRestoreConfirmed(res.status, data)) {
      showErr(t("err_restore_unconfirmed"));
      return;
    }
    $("restore-totp").value = "";
    restoreDialog.close();
    showGlobalStatus(t("status_msg_restored"));
  });

  // ---- render -------------------------------------------------------------------------------------------------------
  function detStatusLabel(status) {
    return DET_STATUSES.includes(status) ? t(`det_status_${status}`) : "";
  }

  function detTypeLabel(type) {
    const key = `type_${type}`;
    return state.i18n[key] || "";
  }

  function renderAll() {
    renderPreviewAndTimeline();
    renderDetectionList();
  }

  function renderPreviewAndTimeline() {
    $("time-display").textContent = `${formatTime(state.currentTimeMs)} / ${formatTime(TOTAL_DURATION_MS)}`;

    const activeDets = state.detections.filter(
      (d) => d.status !== "rejected" && state.currentTimeMs >= d.start_ms && state.currentTimeMs <= d.end_ms
    );

    const overlay = $("bbox-overlay");
    clear(overlay);
    activeDets.forEach((det) => {
      if (!Array.isArray(det.bbox)) return;
      const [x, y, w, h] = det.bbox.map(Number);
      const btn = el(
        "button",
        {
          className: `bbox-item${det.status === "approved" ? " approved" : ""}${
            state.selectedDetId === det.id ? " active-highlight" : ""
          }`,
          attrs: {
            type: "button",
            "aria-label": t("det_aria", {
              id: det.id,
              type: detTypeLabel(det.type),
              status: detStatusLabel(det.status),
            }),
          },
        },
        [el("span", { className: "bbox-tag", text: detTypeLabel(det.type) })]
      );
      btn.style.left = `${x * 100}%`;
      btn.style.top = `${y * 100}%`;
      btn.style.width = `${w * 100}%`;
      btn.style.height = `${h * 100}%`;
      btn.addEventListener("click", () => {
        state.selectedDetId = det.id;
        renderAll();
      });
      overlay.appendChild(btn);
    });

    const markers = $("timeline-markers");
    clear(markers);
    state.detections
      .filter((d) => d.status !== "rejected")
      .forEach((det) => {
        const leftPct = (det.start_ms / TOTAL_DURATION_MS) * 100;
        const widthPct = Math.max(((det.end_ms - det.start_ms) / TOTAL_DURATION_MS) * 100, 1.5);
        const marker = el("button", {
          className: `marker-bar${det.status === "approved" ? " approved" : ""}`,
          attrs: {
            type: "button",
            "aria-label": t("marker_aria", { id: det.id, time: formatTime(det.start_ms) }),
          },
        });
        marker.style.left = `${leftPct}%`;
        marker.style.width = `${widthPct}%`;
        marker.addEventListener("click", () => {
          state.currentTimeMs = det.start_ms;
          state.selectedDetId = det.id;
          slider.value = state.currentTimeMs;
          renderAll();
        });
        markers.appendChild(marker);
      });
  }

  function renderDetectionList() {
    const pendingList = state.detections.filter((d) => d.status === "auto" || d.status === "manual");
    const approvedList = state.detections.filter((d) => d.status === "approved");

    $("count-pending").textContent = pendingList.length;
    $("count-approved").textContent = approvedList.length;

    const visibleItems = state.activeTab === "pending" ? pendingList : approvedList;
    const ul = $("detections-list");
    clear(ul);

    if (visibleItems.length === 0) {
      ul.appendChild(el("li", { text: t("empty_list") }));
      return;
    }

    visibleItems.forEach((det) => {
      const labelInfo = det.label ? ` [${det.label}]` : "";
      const confidence = Math.round((Number(det.confidence) || 0) * 100);
      const actions = [];
      if (det.status !== "approved") {
        const approveBtn = el("button", {
          className: "btn btn-success btn-approve-item",
          text: t("btn_det_approve"),
          attrs: { type: "button" },
        });
        approveBtn.addEventListener("click", () => updateDetectionStatus(det.id, "approved"));
        actions.push(approveBtn);
      }
      const rejectBtn = el("button", {
        className: "btn btn-danger btn-reject-item",
        text: t("btn_det_reject"),
        attrs: { type: "button" },
      });
      rejectBtn.addEventListener("click", () => updateDetectionStatus(det.id, "rejected"));
      actions.push(rejectBtn);

      const li = el("li", { className: `det-card${state.selectedDetId === det.id ? " selected" : ""}` }, [
        el("div", { className: "det-header" }, [
          el("span", { text: `${detTypeLabel(det.type)}${labelInfo}` }),
          el("span", { text: `#${det.id}` }),
        ]),
        el("div", {
          className: "det-meta",
          text: [
            t("det_item_time", { start: formatTime(det.start_ms), end: formatTime(det.end_ms) }),
            t("det_item_confidence", { pct: confidence }),
            t("det_item_status", { status: detStatusLabel(det.status) }),
          ].join(" | "),
        }),
        el("div", { className: "det-actions" }, actions),
      ]);

      li.addEventListener("click", (e) => {
        if (e.target.tagName === "BUTTON") return;
        state.currentTimeMs = det.start_ms;
        state.selectedDetId = det.id;
        slider.value = state.currentTimeMs;
        renderAll();
      });
      ul.appendChild(li);
    });
  }

  // zapamiętaj bazowe aria-describedby, żeby po poprawie błędu je przywrócić
  document.querySelectorAll("input").forEach((c) => {
    const base = c.getAttribute("aria-describedby");
    if (base) c.dataset.baseDescribedby = base;
  });

  loadTranslations().then(() => {
    resetJobUI();
    renderAll();
  });
})();
