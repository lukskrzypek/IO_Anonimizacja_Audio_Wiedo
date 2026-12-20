(() => {
  const L = window.GuiLogic;
  const DEFAULT_DURATION_MS = 60000;
  const POLL_INTERVAL_MS = 600;
  const NET_RETRY_MS = 2000;
  const NET_RETRY_MAX = 5;
  const PREVIEW_REFRESH_MAX = 2;
  const DET_STATUSES = ["auto", "manual", "approved", "rejected"];

  const TYPE_STYLES = {
    face: { stroke: "#facc15", fill: "rgba(250, 204, 21, 0.22)", dash: [] },
    plate: { stroke: "#38bdf8", fill: "rgba(56, 189, 248, 0.22)", dash: [8, 4] },
    text: { stroke: "#f472b6", fill: "rgba(244, 114, 182, 0.22)", dash: [3, 3] },
  };

  const state = {
    i18n: {},
    ...L.createInitialUiState(DEFAULT_DURATION_MS),
    rafId: null,
    pollTimeout: null,
    pollRun: 0,
    jobs: [],
    jobName: "",
  };

  const $ = (id) => document.getElementById(id);
  const activeObjectUrls = new Set();

  function revokeAllObjectUrls() {
    activeObjectUrls.forEach((url) => {
      try {
        URL.revokeObjectURL(url);
      } catch (err) {
        // ignoruj błędy zwalniania URL
      }
    });
    activeObjectUrls.clear();
  }

  // ---- teksty ------------------------------------------------------------------------------
  async function loadTranslations() {
    const res = await fetch("/static/i18n_pl.json");
    state.i18n = await res.json();
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const key = node.getAttribute("data-i18n");
      if (state.i18n[key]) node.textContent = state.i18n[key];
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((node) => {
      node.setAttribute("aria-label", t(node.dataset.i18nAria));
    });
  }

  function t(key, params) {
    const template = state.i18n[key] || key;
    return params ? L.format(template, params) : template;
  }

  function formatTime(ms) {
    const safeMs = Math.max(0, Number(ms) || 0);
    const totalSec = safeMs / 1000;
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
    const session = state.session;
    const headers = Object.assign({}, options.headers || {});
    if (state.session && state.session.token) {
      headers.Authorization = `Bearer ${state.session.token}`;
    }
    const res = await fetch(path, Object.assign({}, options, { headers }));
    if (res.status === 401 && session && session === state.session) {
      const info = L.buildSessionExpiredInfo({ lastAction: state.lastAction });
      resetToLogin(t(info.key, info.params));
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
    return L.messagePl(data, t(fallbackKey));
  }

  function stopOverlayLoop() {
    if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
  }

  function stopPolling() {
    state.pollRun += 1;
    if (state.pollTimeout) clearTimeout(state.pollTimeout);
    state.pollTimeout = null;
  }

  function clearCanvasOverlay() {
    const canvas = $("bbox-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
  }

  function resetMediaPlayers() {
    stopOverlayLoop();
    const video = $("preview-video");
    const audio = $("preview-audio");
    video.pause();
    if (video.src?.startsWith("blob:")) {
      URL.revokeObjectURL(video.src);
      $("heading-preview").textContent = t("panel_preview_title");
    }
    video.removeAttribute("src");
    video.load();
    video.hidden = true;

    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    $("audio-viewport").hidden = true;

    $("video-viewport").hidden = false;
    $("preview-placeholder").hidden = false;
    $("bbox-canvas").hidden = true;
    clearCanvasOverlay();
    state.previewUrl = null;
    state.previewRefreshCount = 0;
    state.durationMs = DEFAULT_DURATION_MS;
    state.currentTimeMs = 0;
    $("timeline-slider").max = String(DEFAULT_DURATION_MS);
    $("timeline-slider").value = "0";
  }

  function resetToLogin(message) {
    stopPolling();
    clearJobs();
    state.jobName = "";
    $("skip-link").hash = "login-screen";
    resetMediaPlayers();
    clearCanvasOverlay();
    revokeAllObjectUrls();
    Object.assign(state, L.createInitialUiState(DEFAULT_DURATION_MS));
    setDrawingMode(false);
    closeManualMaskForm();
    $("input-password").value = "";
    $("input-totp").value = "";
    $("job-config-form").reset();
    resetJobUI();
    renderAll();
    renderReport(null);
    if ($("restore-dialog").open) $("restore-dialog").close();
    if ($("reject-dialog").open) $("reject-dialog").close();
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
    if (window.history && typeof window.history.replaceState === "function") {
      window.history.replaceState(null, "", window.location.pathname);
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

  // ---- status zadania i publikacji ------------------------------------------------------------
  function updateJobProgressUI(status, progress) {
    state.jobStatus = status || null;
    displayProgress(status, progress);
    updateReviewStateUI();
  }

  function displayProgress(status, progress) {
    const pct = L.clampPercent(progress);
    $("job-status-text").textContent = t("job_status_progress", { status: t(L.jobStatusKey(status)), pct });
    $("job-progress-percent").textContent = `${pct}%`;
    const bar = $("job-progress-bar");
    bar.value = pct;
    bar.textContent = `${pct}%`;
  }

  function updateReviewStateUI() {
    const canEdit = Boolean(state.jobId && state.jobStatus === "review" && !state.isRendering);
    $("stale-preview-banner").hidden = !(state.previewStale && state.jobStatus === "review");
    $("btn-apply-render").disabled = !canEdit;
    $("btn-toggle-draw").disabled = !canEdit || state.isAudioMode;
    $("mask-type").disabled = !canEdit || state.isAudioMode;
    $("btn-toggle-mask-form").disabled = !canEdit || state.isAudioMode;
    $("btn-reject-job").disabled = !canEdit;

    const reasonKey = L.getPublishBlockReason({
      jobId: state.jobId,
      jobStatus: state.jobStatus,
      previewStale: state.previewStale,
      isRendering: state.isRendering,
    });
    const approveBtn = $("btn-approve-job");
    const reasonBox = $("publish-disabled-reason");
    if (reasonKey) {
      approveBtn.disabled = true;
      reasonBox.textContent = t(reasonKey);
    } else {
      approveBtn.disabled = false;
      reasonBox.textContent = "";
    }
  }

  function resetJobUI() {
    $("heading-settings").textContent = t("panel_settings_title");
    $("btn-new").hidden = false;
    state.jobStatus = null;
    state.previewStale = false;
    state.isRendering = false;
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
    updateReviewStateUI();
  }

  function renderWarnings(codes) {
    const box = $("job-warnings");
    const list = $("job-warnings-list");
    clear(list);
    const entries = L.warningEntries(codes);
    entries.forEach((e) => list.appendChild(el("li", { text: t(e.key, { code: e.code }) })));
    box.hidden = entries.length === 0;
  }

  function startJobPolling(jobId, opts = {}) {
    stopPolling();
    state.lastAction = "sprawdzanie statusu zadania";
    const isRenderPoll = Boolean(opts.isRender);
    const run = state.pollRun;
    const submitBtn = $("btn-anonymize");
    const retryBtn = $("btn-retry-poll");
    submitBtn.disabled = true;
    retryBtn.hidden = true;
    let netFailures = 0;

    const finishWithError = (key) => {
      submitBtn.disabled = false;
      state.isRendering = false;
      retryBtn.hidden = false;
      updateReviewStateUI();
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

      state.previewStale = Boolean(data.preview_stale);
      updateJobProgressUI(data.status, data.progress);
      renderWarnings(data.warnings);

      if (!L.isPollingDone(data.status)) {
        schedule(POLL_INTERVAL_MS);
        return;
      }

      submitBtn.disabled = false;
      state.isRendering = false;
      updateReviewStateUI();

      if (data.status === "error") {
        showGlobalStatus(serverMessage(data, "status_msg_job_error"), true);
      } else if (L.jobView(data.status) === "review") {
        if ($("preview-video").src?.startsWith("blob:")) resetMediaPlayers();
        const time = isRenderPoll ? state.currentTimeMs : 0;
        const [loaded] = await Promise.all([fetchDetections(), fetchReport()]);
        if (run !== state.pollRun) return;
        const preview = await loadPreviewMedia(time);
        if (run !== state.pollRun || !loaded || !preview) return;
        const key = data.status === "published" ? "status_msg_published"
          : isRenderPoll ? "status_msg_render_done" : "status_msg_anonymized";
        showGlobalStatus(t(key));
      } else {
        showGlobalStatus(t("status_msg_rejected"));
      }
    }

    pollOnce();
  }

  $("btn-retry-poll").addEventListener("click", () => {
    if (state.jobId) startJobPolling(state.jobId, { isRender: state.isRendering });
  });

  // ---- odtwarzacz podglądu (/preview/<token> + obsługa wygaśnięcia 410) ----------------------
  function activeMediaElement() {
    return state.isAudioMode ? $("preview-audio") : $("preview-video");
  }

  function detectAudioMode() {
    if (state.jobName) return L.extensionOf(state.jobName) === ".mp3";
    if (state.selectedFile && L.extensionOf(state.selectedFile.name) === ".mp3") {
      return true;
    }
    if (state.detections.length > 0 && state.detections.every((d) => L.isAudioDetType(d.type))) {
      return true;
    }
    return false;
  }

  async function loadPreviewMedia(restoreTimeMs, isRefresh = false) {
    if (!state.jobId) return;
    const run = state.pollRun;
    state.lastAction = "pobieranie linku do podglądu";
    let res;
    try {
      res = await api(`/jobs/${encodeURIComponent(state.jobId)}/preview-link`, { method: "POST" });
    } catch (err) {
      if (run === state.pollRun) showGlobalStatus(t("err_network"), true);
      return;
    }
    const data = await readJson(res);
    if (run !== state.pollRun) return;
    if (!res.ok) {
      if (res.status !== 401) {
        showGlobalStatus(serverMessage(data, "err_preview_link"), true);
      }
      return;
    }
    if (!data || typeof data.url !== "string") {
      showGlobalStatus(t("err_preview_link"), true);
      return;
    }

    if (!isRefresh) {
      state.previewRefreshCount = 0;
    }

    state.isAudioMode = detectAudioMode();
    state.previewUrl = data.url;

    const video = $("preview-video");
    const audio = $("preview-audio");
    const canvas = $("bbox-canvas");

    if (state.isAudioMode) {
      video.pause();
      video.removeAttribute("src");
      video.hidden = true;
      canvas.hidden = true;
      $("video-viewport").hidden = true;
      $("audio-viewport").hidden = false;

      audio.dataset.restoreSec = String((Number(restoreTimeMs) || 0) / 1000);
      audio.src = data.url;
      audio.load();
    } else {
      audio.pause();
      audio.removeAttribute("src");
      $("audio-viewport").hidden = true;
      $("video-viewport").hidden = false;
      $("preview-placeholder").hidden = true;
      video.hidden = false;
      canvas.hidden = false;

      video.dataset.restoreSec = String((Number(restoreTimeMs) || 0) / 1000);
      video.src = data.url;
      video.load();
      startOverlayLoop();
    }
    updateReviewStateUI();
    return true;
  }

  async function handleMediaError(mediaEl) {
    if (!state.jobId || !state.previewUrl) return;
    if (state.previewRefreshCount >= PREVIEW_REFRESH_MAX) {
      showGlobalStatus(t("err_preview_link"), true);
      return;
    }
    state.previewRefreshCount += 1;
    const savedMs = Math.round((mediaEl.currentTime || 0) * 1000) || state.currentTimeMs;

    try {
      const probe = await fetch(state.previewUrl, { headers: { Range: "bytes=0-0" } });
      if (probe.status === 410) {
        await loadPreviewMedia(savedMs, true);
        showGlobalStatus(t("status_msg_preview_refreshed"));
        return;
      }
    } catch (err) {
      // Spróbuj odświeżyć link mimo błędu sondy
    }
    await loadPreviewMedia(savedMs, true);
  }

  function bindMediaEvents(mediaEl) {
    mediaEl.addEventListener("loadedmetadata", () => {
      if (Number.isFinite(mediaEl.duration) && mediaEl.duration > 0) {
        state.durationMs = Math.round(mediaEl.duration * 1000);
        $("timeline-slider").max = String(state.durationMs);
      }
      const restoreSec = Number(mediaEl.dataset.restoreSec || "0");
      if (restoreSec > 0 && (!Number.isFinite(mediaEl.duration) || restoreSec < mediaEl.duration)) {
        mediaEl.currentTime = restoreSec;
      }
      mediaEl.dataset.restoreSec = "0";
      state.currentTimeMs = Math.round((mediaEl.currentTime || 0) * 1000);
      $("timeline-slider").value = String(state.currentTimeMs);
      renderPreviewAndTimeline();
    });

    mediaEl.addEventListener("timeupdate", () => {
      state.currentTimeMs = Math.round((mediaEl.currentTime || 0) * 1000);
      $("timeline-slider").value = String(state.currentTimeMs);
      $("time-display").textContent = `${formatTime(state.currentTimeMs)} / ${formatTime(state.durationMs)}`;
      drawCanvasOverlay();
    });

    mediaEl.addEventListener("error", () => {
      handleMediaError(mediaEl);
    });
  }

  bindMediaEvents($("preview-video"));
  bindMediaEvents($("preview-audio"));

  // ---- nakładka <canvas> i rysowanie masek ---------------------------------------------------
  function getVideoContentRect() {
    const canvas = $("bbox-canvas");
    const video = $("preview-video");
    const rect = canvas.getBoundingClientRect();
    const cw = Math.round(rect.width);
    const ch = Math.round(rect.height);
    if (canvas.width !== cw || canvas.height !== ch) {
      canvas.width = cw;
      canvas.height = ch;
    }
    return L.computeVideoContentRect(cw, ch, video.videoWidth, video.videoHeight);
  }

  function drawCanvasOverlay() {
    const canvas = $("bbox-canvas");
    if (canvas.hidden || state.isAudioMode) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const contentRect = getVideoContentRect();
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const activeDets = L.getActiveVideoDetections(state.detections, state.currentTimeMs);
    ctx.font = "600 12px system-ui, -apple-system, sans-serif";
    ctx.textBaseline = "top";

    activeDets.forEach((det) => {
      const box = L.bboxToCanvasRect(det.bbox, contentRect);
      if (!box) return;

      const style = TYPE_STYLES[det.type] || TYPE_STYLES.face;
      const isSelected = state.selectedDetId === det.id;

      ctx.save();
      ctx.fillStyle = style.fill;
      ctx.fillRect(box.x, box.y, box.w, box.h);

      ctx.lineWidth = isSelected ? 4 : 2.5;
      ctx.strokeStyle = isSelected ? "#ffffff" : style.stroke;
      ctx.setLineDash(det.status === "manual" ? [4, 3] : style.dash);
      ctx.strokeRect(box.x, box.y, box.w, box.h);

      if (isSelected) {
        ctx.lineWidth = 2;
        ctx.strokeStyle = style.stroke;
        ctx.setLineDash([]);
        ctx.strokeRect(box.x - 2, box.y - 2, box.w + 4, box.h + 4);
      }

      const tagText = `${detTypeLabel(det.type)} [${detStatusLabel(det.status)}]`;
      const textWidth = ctx.measureText(tagText).width;
      const labelH = 18;
      const labelY = box.y >= labelH ? box.y - labelH : box.y;

      ctx.setLineDash([]);
      ctx.fillStyle = "#111827";
      ctx.fillRect(box.x, labelY, textWidth + 8, labelH);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(tagText, box.x + 4, labelY + 3);
      ctx.restore();
    });

    if (state.isDrawingMode && state.dragStart && state.dragCurrent) {
      const rx = Math.min(state.dragStart.x, state.dragCurrent.x);
      const ry = Math.min(state.dragStart.y, state.dragCurrent.y);
      const rw = Math.abs(state.dragCurrent.x - state.dragStart.x);
      const rh = Math.abs(state.dragCurrent.y - state.dragStart.y);

      ctx.save();
      ctx.fillStyle = "rgba(11, 87, 208, 0.25)";
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(rx, ry, rw, rh);
      ctx.restore();
    }
  }

  function startOverlayLoop() {
    stopOverlayLoop();
    const tick = () => {
      const video = $("preview-video");
      if (!video.paused && !video.ended) {
        state.currentTimeMs = Math.round(video.currentTime * 1000);
        $("timeline-slider").value = String(state.currentTimeMs);
        $("time-display").textContent = `${formatTime(state.currentTimeMs)} / ${formatTime(state.durationMs)}`;
      }
      drawCanvasOverlay();
      state.rafId = requestAnimationFrame(tick);
    };
    state.rafId = requestAnimationFrame(tick);
  }

  function setDrawingMode(enabled) {
    state.isDrawingMode = Boolean(enabled);
    state.dragStart = null;
    state.dragCurrent = null;
    const btn = $("btn-toggle-draw");
    const canvas = $("bbox-canvas");
    btn.setAttribute("aria-pressed", String(state.isDrawingMode));
    canvas.classList.toggle("drawing-active", state.isDrawingMode);
    drawCanvasOverlay();
  }

  $("btn-toggle-draw").addEventListener("click", () => {
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }
    setDrawingMode(!state.isDrawingMode);
  });

  const bboxCanvas = $("bbox-canvas");
  bboxCanvas.addEventListener("pointerdown", (e) => {
    if (!state.isDrawingMode || state.jobStatus !== "review" || state.isRendering) return;
    const rect = bboxCanvas.getBoundingClientRect();
    state.dragStart = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    state.dragCurrent = { ...state.dragStart };
    bboxCanvas.setPointerCapture(e.pointerId);
    drawCanvasOverlay();
  });

  bboxCanvas.addEventListener("pointermove", (e) => {
    if (!state.dragStart) return;
    const rect = bboxCanvas.getBoundingClientRect();
    state.dragCurrent = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    drawCanvasOverlay();
  });

  bboxCanvas.addEventListener("pointerup", async (e) => {
    if (!state.dragStart) return;
    bboxCanvas.releasePointerCapture(e.pointerId);
    const start = state.dragStart;
    const end = state.dragCurrent || start;
    state.dragStart = null;
    state.dragCurrent = null;

    const contentRect = getVideoContentRect();
    const bbox = L.canvasDragToBbox(start.x, start.y, end.x, end.y, contentRect);
    setDrawingMode(false);

    if (!bbox) {
      showGlobalStatus(t("err_draw_too_small"), true);
      return;
    }

    await createManualDetection(L.drawnMask($("mask-type").value, bbox, state.currentTimeMs, state.durationMs));
  });

  // ---- formularz klawiaturowy ręcznej maski -------------------------------------------------
  function openManualMaskForm() {
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }
    clearManualMaskErrors();
    const startSec = Math.round((state.currentTimeMs / 1000) * 10) / 10;
    const endSec = Math.min(Math.round((state.durationMs / 1000) * 10) / 10, startSec + 4);
    $("mask-start").value = String(startSec);
    $("mask-end").value = String(endSec > startSec ? endSec : startSec + 1);
    $("manual-mask-drawer").hidden = false;
    $("btn-toggle-mask-form").setAttribute("aria-expanded", "true");
    $("mask-x").focus();
  }

  function closeManualMaskForm() {
    $("manual-mask-drawer").hidden = true;
    $("btn-toggle-mask-form").setAttribute("aria-expanded", "false");
    clearManualMaskErrors();
  }

  function clearManualMaskErrors() {
    setFieldError($("mask-type"), "mask-type-error", "");
    setFieldError($("mask-x"), "mask-x-error", "");
    setFieldError($("mask-y"), "mask-y-error", "");
    setFieldError($("mask-w"), "mask-w-error", "");
    setFieldError($("mask-h"), "mask-h-error", "");
    setFieldError($("mask-start"), "mask-start-error", "");
    setFieldError($("mask-end"), "mask-end-error", "");
  }

  $("btn-toggle-mask-form").addEventListener("click", () => {
    if ($("manual-mask-drawer").hidden) openManualMaskForm();
    else closeManualMaskForm();
  });

  $("btn-cancel-manual-mask").addEventListener("click", () => {
    closeManualMaskForm();
    $("btn-toggle-mask-form").focus();
  });

  $("manual-mask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearManualMaskErrors();
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }

    const validation = L.validateManualMaskInput(
      {
        type: $("mask-type").value,
        xPct: $("mask-x").value,
        yPct: $("mask-y").value,
        wPct: $("mask-w").value,
        hPct: $("mask-h").value,
        startSec: $("mask-start").value,
        endSec: $("mask-end").value,
      },
      state.durationMs
    );

    if (!validation.ok) {
      const fieldMap = {
        type: [$("mask-type"), "mask-type-error"],
        xPct: [$("mask-x"), "mask-x-error"],
        yPct: [$("mask-y"), "mask-y-error"],
        wPct: [$("mask-w"), "mask-w-error"],
        hPct: [$("mask-h"), "mask-h-error"],
        startSec: [$("mask-start"), "mask-start-error"],
        endSec: [$("mask-end"), "mask-end-error"],
      };
      let firstInvalid = null;
      Object.entries(validation.errors).forEach(([field, errKey]) => {
        const entry = fieldMap[field];
        if (entry) {
          setFieldError(entry[0], entry[1], t(errKey));
          if (!firstInvalid) firstInvalid = entry[0];
        }
      });
      if (firstInvalid) firstInvalid.focus();
      return;
    }

    const ok = await createManualDetection(validation.payload);
    if (ok) {
      closeManualMaskForm();
      $("btn-toggle-mask-form").focus();
    }
  });

  async function createManualDetection(payload) {
    if (state.jobStatus !== "review" || state.isRendering || state.isAudioMode) return false;
    const run = state.pollRun;
    state.lastAction = "dodawanie ręcznej maski";
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/detections`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await readJson(res);
      if (run !== state.pollRun) return false;
      if (!res.ok) {
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return false;
      }
      state.detections.push(data);
      state.selectedDetId = data.id;
      state.previewStale = true;
      updateReviewStateUI();
      renderAll();
      showGlobalStatus(t("status_msg_manual_added"));
      return true;
    } catch (err) {
      showGlobalStatus(t("err_network"), true);
      return false;
    }
  }

  // ---- ponowne renderowanie (Zastosuj zmiany) -----------------------------------------------
  $("btn-apply-render").addEventListener("click", async () => {
    if (!state.jobId || state.jobStatus !== "review" || state.isRendering) return;
    state.lastAction = "aktualizacja podglądu";
    const run = state.pollRun;
    state.isRendering = true;
    updateReviewStateUI();

    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/render`, { method: "POST" });
      const data = await readJson(res);
      if (run !== state.pollRun) return;
      if (!res.ok) {
        state.isRendering = false;
        updateReviewStateUI();
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return;
      }
      updateJobProgressUI("running", 0);
      showGlobalStatus(t("status_msg_render_started"));
      startJobPolling(state.jobId, { isRender: true });
    } catch (err) {
      if (run !== state.pollRun) return;
      state.isRendering = false;
      updateReviewStateUI();
      showGlobalStatus(t("err_network"), true);
    }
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
      errBox.textContent = t(L.classifyLoginError(res.status, data && data.code));
      errBox.hidden = false;
      return;
    }

    $("input-password").value = "";
    $("input-totp").value = "";
    state.session = data;
    enterWorkspace();
  });

  function enterWorkspace() {
    $("login-screen").hidden = true;
    $("app-screen").hidden = false;
    $("user-info").textContent = `${t("user_badge_prefix")} ${state.session.user} (${state.session.role})`;
    $("btn-restore").disabled = state.session.role !== "authorized";
    showJobs();
  }

  function clearJobs() {
    state.jobs = [];
    clear($("jobs-body"));
    $("jobs-live").textContent = "";
    $("jobs-empty").hidden = true;
    $("jobs-table").hidden = true;
  }

  function switchView(list) {
    stopPolling();
    clearJobs();
    resetMediaPlayers();
    setDrawingMode(false);
    closeManualMaskForm();
    const session = state.session;
    Object.assign(state, L.createInitialUiState(DEFAULT_DURATION_MS), { session, jobName: "" });
    $("filter-det-type").value = state.filterType;
    $("filter-det-status").value = state.filterStatus;
    $("job-config-form").reset();
    $("manual-mask-form").reset();
    resetJobUI();
    renderAll();
    renderReport(null);
    $("global-status").hidden = true;
    $("jobs-screen").hidden = !list;
    $("btn-jobs").hidden = list;
    $("main-workspace").hidden = list;
    $("job-actions").hidden = list;
    $("skip-link").hash = list ? "jobs-screen" : "main-workspace";
  }

  function showJobs() {
    switchView(true);
    $("jobs-screen").focus();
    refreshJobs();
  }

  function openJob(job) {
    switchView(false);
    $("job-config-form").hidden = Boolean(job);
    $("btn-new").hidden = !job;
    if (!job) {
      $("input-file").focus();
      return;
    }
    state.jobId = job.job_id;
    state.jobName = job.display_name;
    $("heading-settings").textContent = job.display_name;
    $("preview-file-caption").textContent = job.display_name;
    // Podsumowanie z listy może być nieaktualne. Edycję odblokuje dopiero GET /jobs/{id}.
    displayProgress(job.status, job.progress);
    renderWarnings(job.warnings);
    $("main-workspace").focus();
    startJobPolling(job.job_id);
  }

  function renderJobs(jobs) {
    const body = $("jobs-body");
    const focused = body.contains(document.activeElement) ? document.activeElement.dataset.jobId : null;
    const changes = L.changedJobs(state.jobs, jobs);
    state.jobs = jobs;
    clear(body);
    let restoreFocus;
    for (const job of jobs) {
      const button = el("button", {
        className: "btn btn-secondary", text: t("jobs_open"),
        attrs: { type: "button", "data-job-id": job.job_id },
      });
      if (job.job_id === focused) restoreFocus = button;
      button.addEventListener("click", () => openJob(job));
      body.appendChild(el("tr", {}, [
        el("th", { text: job.display_name, attrs: { scope: "row" } }),
        el("td", { text: t(L.jobStatusKey(job.status)) }),
        el("td", { text: `${L.clampPercent(job.progress)}%` }),
        el("td", { text: new Date(job.created_at * 1000).toLocaleString("pl-PL") }),
        el("td", { text: job.warnings.length }),
        el("td", {}, [button]),
      ]));
    }
    $("jobs-empty").hidden = jobs.length !== 0;
    $("jobs-table").hidden = jobs.length === 0;
    if (restoreFocus) restoreFocus.focus({ preventScroll: true });
    if (changes.length) {
      $("jobs-live").textContent = changes.map((job) =>
        `${job.display_name}: ${t(L.jobStatusKey(job.status))}`).join(". ");
    }
  }

  async function refreshJobs() {
    stopPolling();
    const run = state.pollRun;
    state.lastAction = "pobieranie listy zadań";
    let res;
    try {
      res = await api("/jobs");
    } catch (err) {
      if (run !== state.pollRun) return;
      showGlobalStatus(t("err_network"), true);
    }
    if (res) {
      const jobs = await readJson(res);
      if (run !== state.pollRun) return;
      if (res.ok && Array.isArray(jobs)) {
        $("global-status").hidden = true;
        renderJobs(jobs);
      } else {
        showGlobalStatus(serverMessage(jobs, "jobs_failed"), true);
      }
    }
    const delay = L.jobsRefreshDelay(state.jobs);
    if (delay !== null) state.pollTimeout = setTimeout(refreshJobs, delay);
  }

  $("btn-jobs").addEventListener("click", showJobs);
  $("btn-new").addEventListener("click", () => openJob(null));
  $("btn-refresh").addEventListener("click", refreshJobs);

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
    const run = state.pollRun;
    state.lastAction = "pobieranie wykryć";
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/detections`);
      const data = await readJson(res);
      if (run !== state.pollRun) return;
      if (!res.ok || !Array.isArray(data)) {
        if (res.status !== 401) showGlobalStatus(t("err_action_failed"), true);
        return;
      }
      state.detections = data;
      if (!data.some((det) => det.id === state.selectedDetId)) state.selectedDetId = null;
      renderAll();
      return true;
    } catch (err) {
      if (run === state.pollRun) showGlobalStatus(t("err_network"), true);
    }
  }

  // ---- raport pliku (Zadanie 2) -------------------------------------------------------------------
  function showReportError(message) {
    state.reportData = null;
    clear($("report-tbody"));
    $("report-table").hidden = true;
    $("report-empty").hidden = true;
    $("btn-download-report").hidden = true;
    $("report-error-text").textContent = message;
    $("report-error").hidden = false;
  }

  function renderReport(report) {
    const tbody = $("report-tbody");
    const table = $("report-table");
    const emptyBox = $("report-empty");
    const errBox = $("report-error");
    const downloadBtn = $("btn-download-report");

    clear(tbody);
    errBox.hidden = true;

    const rows = L.buildReportRows(report);
    if (rows.length === 0) {
      state.reportData = null;
      table.hidden = true;
      downloadBtn.hidden = true;
      emptyBox.hidden = false;
      return;
    }

    state.reportData = report;
    rows.forEach((row) => {
      tbody.appendChild(
        el("tr", {}, [
          el("th", { text: t(row.key), attrs: { scope: "row" } }),
          el("td", { text: row.value }),
        ])
      );
    });
    emptyBox.hidden = true;
    table.hidden = false;
    downloadBtn.hidden = false;
  }

  async function fetchReport() {
    if (!state.jobId) return;
    const run = state.pollRun;
    state.lastAction = "pobieranie raportu";
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/report`);
      const data = await readJson(res);
      if (run !== state.pollRun || res.status === 401) return;
      if (!res.ok) {
        const msg =
          res.status === 404
            ? t("err_report_not_found")
            : serverMessage(data, "err_report_failed");
        showReportError(msg);
        return;
      }
      if (!data) {
        showReportError(t("err_report_failed"));
        return;
      }
      renderReport(data);
    } catch (err) {
      if (run === state.pollRun) showReportError(t("err_report_network"));
    }
  }

  $("btn-retry-report").addEventListener("click", () => {
    if (state.jobId) fetchReport();
  });

  $("btn-download-report").addEventListener("click", () => {
    if (!state.reportData) return;
    const json = JSON.stringify(state.reportData, null, 2);
    const blob = new Blob([json], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    activeObjectUrls.add(url);
    const link = el("a", {
      attrs: {
        href: url,
        download: L.buildReportFilename(state.jobId),
      },
    });
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    activeObjectUrls.delete(url);
  });

  // ---- formularz zadania ----------------------------------------------------------------------------
  $("input-file").addEventListener("change", (e) => {
    const file = e.target.files[0] || null;
    state.selectedFile = file;
    const isValid = validateFile(file, false);
    resetMediaPlayers();
    if (file && isValid && L.extensionOf(file.name) !== ".mp3") {
      const video = $("preview-video");
      video.src = URL.createObjectURL(file);
      video.hidden = false;
      $("preview-placeholder").hidden = true;
      $("heading-preview").textContent = `${t("panel_preview_title")} – oryginał`;
    }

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

    state.lastAction = "wysyłanie zadania";
    const run = state.pollRun;
    const submitBtn = $("btn-anonymize");
    submitBtn.disabled = true;
    let res;
    try {
      res = await api("/jobs", { method: "POST", body: formData });
    } catch (err) {
      if (run !== state.pollRun) return;
      submitBtn.disabled = false;
      summaryBox.textContent = t("err_network");
      summaryBox.hidden = false;
      showGlobalStatus(t("err_network"), true);
      return;
    }
    const data = await readJson(res);
    if (run !== state.pollRun) return;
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
    state.jobName = state.selectedFile.name;
    $("job-config-form").hidden = true;
    $("heading-settings").textContent = state.jobName;
    $("btn-new").hidden = false;
    state.detections = [];
    state.reportData = null;
    state.selectedDetId = null;
    state.previewStale = false;
    state.isRendering = false;
    renderAll();
    renderReport(null);
    renderWarnings([]);
    updateJobProgressUI("queued", 0);
    showGlobalStatus(t("status_msg_job_started"));
    startJobPolling(state.jobId);
  });

  // ---- podgląd i oś czasu -----------------------------------------------------------------------------
  function seekToMs(ms) {
    const targetMs = Math.max(0, Math.min(state.durationMs, Number(ms) || 0));
    state.currentTimeMs = targetMs;
    $("timeline-slider").value = String(targetMs);
    const media = activeMediaElement();
    if (media && media.src) {
      media.currentTime = targetMs / 1000;
    }
    renderPreviewAndTimeline();
  }

  $("timeline-slider").addEventListener("input", (e) => {
    seekToMs(parseInt(e.target.value, 10));
  });

  $("btn-play-pause").addEventListener("click", () => {
    const media = activeMediaElement();
    if (!media || !media.src) return;
    if (media.paused) {
      media.play().catch(() => {});
    } else {
      media.pause();
    }
  });

  // ---- filtrowanie i statusy wykryć -------------------------------------------------------------------
  $("filter-det-type").addEventListener("change", (e) => {
    state.filterType = e.target.value;
    renderDetectionList();
  });

  $("filter-det-status").addEventListener("change", (e) => {
    state.filterStatus = e.target.value;
    renderDetectionList();
  });

  async function updateDetectionStatus(detId, newStatus) {
    if (!state.jobId || state.isRendering || state.jobStatus !== "review") return;
    const run = state.pollRun;
    state.lastAction = "zmiana statusu wykrycia";
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/detections/${encodeURIComponent(detId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      const data = await readJson(res);
      if (run !== state.pollRun) return;
      if (!res.ok) {
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return;
      }
      const idx = state.detections.findIndex((d) => d.id === detId);
      if (idx !== -1) state.detections[idx] = data;
      state.previewStale = true;
      updateReviewStateUI();
      renderAll();
      showGlobalStatus(t("status_msg_det_updated"));
    } catch (err) {
      if (run === state.pollRun) showGlobalStatus(t("err_network"), true);
    }
  }

  // ---- zatwierdzenie / odrzucenie zadania (własny modal zamiast okna confirm) ----------------------------
  async function finishJob(action, successKey) {
    const run = state.pollRun;
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }
    state.lastAction = action === "approve" ? "publikacja materiału" : "odrzucanie materiału";
    try {
      const res = await api(`/jobs/${encodeURIComponent(state.jobId)}/${action}`, { method: "POST" });
      const data = await readJson(res);
      if (run !== state.pollRun) return;
      if (!res.ok) {
        if (res.status !== 401) showGlobalStatus(serverMessage(data, "err_action_failed"), true);
        return;
      }
      updateJobProgressUI(data && data.status ? data.status : action === "approve" ? "published" : "rejected", 100);
      showGlobalStatus(t(successKey));
    } catch (err) {
      if (run === state.pollRun) showGlobalStatus(t("err_network"), true);
    }
  }

  $("btn-approve-job").addEventListener("click", () => finishJob("approve", "status_msg_published"));

  const rejectDialog = $("reject-dialog");
  $("btn-reject-job").addEventListener("click", () => {
    if (!state.jobId) {
      showGlobalStatus(t("err_no_job"), true);
      return;
    }
    rejectDialog.showModal();
  });

  $("btn-cancel-reject").addEventListener("click", () => {
    rejectDialog.close();
    $("btn-reject-job").focus();
  });

  $("reject-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    rejectDialog.close();
    await finishJob("reject", "status_msg_rejected");
  });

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
    state.lastAction = "odzyskiwanie oryginału";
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
    if (res.status === 401) return;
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

  function selectDetection(det) {
    state.selectedDetId = det.id;
    seekToMs(det.start_ms);
    $("det-selection-live").textContent = t("det_selected_announce", {
      id: det.id,
      type: detTypeLabel(det.type),
      start: formatTime(det.start_ms),
      end: formatTime(det.end_ms),
      status: detStatusLabel(det.status),
    });
    renderAll();
  }

  function renderAll() {
    renderPreviewAndTimeline();
    renderDetectionList();
  }

  function renderPreviewAndTimeline() {
    $("time-display").textContent = `${formatTime(state.currentTimeMs)} / ${formatTime(state.durationMs)}`;
    drawCanvasOverlay();

    const markers = $("timeline-markers");
    clear(markers);
    const totalMs = Math.max(1, state.durationMs);
    state.detections
      .filter((d) => d.status !== "rejected")
      .forEach((det) => {
        const leftPct = Math.min(98.5, Math.max(0, (det.start_ms / totalMs) * 100));
        const widthPct = Math.max(((det.end_ms - det.start_ms) / totalMs) * 100, 1.5);
        const marker = el("button", {
          className: `marker-bar${det.status === "approved" ? " approved" : ""}`,
          attrs: {
            type: "button",
            "aria-label": t("marker_aria", { id: det.id, time: formatTime(det.start_ms) }),
          },
        });
        marker.style.left = `${leftPct}%`;
        marker.style.width = `${Math.min(100 - leftPct, widthPct)}%`;
        marker.addEventListener("click", () => selectDetection(det));
        markers.appendChild(marker);
      });
  }

  function renderDetectionList() {
    const visibleItems = L.filterAndSortDetections(state.detections, {
      type: state.filterType,
      status: state.filterStatus,
    });

    const ul = $("detections-list");
    clear(ul);

    if (visibleItems.length === 0) {
      ul.appendChild(el("li", { text: t("empty_list") }));
      return;
    }

    const canEdit = Boolean(state.jobId && state.jobStatus === "review" && !state.isRendering);

    visibleItems.forEach((det) => {
      const isAudio = L.isAudioDetType(det.type);
      const labelInfo = det.label ? ` [${det.label}]` : "";
      const confidence = Math.round((Number(det.confidence) || 0) * 100);
      const isSelected = state.selectedDetId === det.id;

      const actions = [];
      if (det.status === "rejected") {
        const restoreBtn = el("button", {
          className: "btn btn-secondary btn-restore-item",
          text: t("btn_det_restore"),
          attrs: { type: "button" },
        });
        restoreBtn.disabled = !canEdit;
        restoreBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          updateDetectionStatus(det.id, "auto");
        });
        actions.push(restoreBtn);
      } else {
        const rejectBtn = el("button", {
          className: "btn btn-danger btn-reject-item",
          text: t("btn_det_reject"),
          attrs: { type: "button" },
        });
        rejectBtn.disabled = !canEdit;
        rejectBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          updateDetectionStatus(det.id, "rejected");
        });
        actions.push(rejectBtn);
      }

      const headerChildren = [
        el("span", {}, [
          document.createTextNode(`${detTypeLabel(det.type)}${labelInfo}`),
          ...(isAudio ? [el("span", { className: "det-badge-audio", text: t("det_audio_badge") })] : []),
        ]),
        el("span", { text: `#${det.id}` }),
      ];

      const li = el(
        "li",
        {
          className: `det-card${isSelected ? " selected" : ""}${det.status === "rejected" ? " rejected-card" : ""}`,
          attrs: {
            tabindex: "0",
            "aria-current": isSelected ? "true" : "false",
          },
        },
        [
          el("div", { className: "det-header" }, headerChildren),
          el("div", {
            className: "det-meta",
            text: [
              t("det_item_time", { start: formatTime(det.start_ms), end: formatTime(det.end_ms) }),
              t("det_item_confidence", { pct: confidence }),
              t("det_item_status", { status: detStatusLabel(det.status) }),
            ].join(" | "),
          }),
          el("div", { className: "det-actions" }, actions),
        ]
      );

      li.addEventListener("click", (e) => {
        if (e.target.tagName === "BUTTON") return;
        selectDetection(det);
      });
      li.addEventListener("keydown", (e) => {
        if (e.target.tagName === "BUTTON") return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectDetection(det);
        }
      });

      ul.appendChild(li);
    });
  }

  // zapamiętaj bazowe aria-describedby, żeby po poprawie błędu je przywrócić
  document.querySelectorAll("input, select").forEach((c) => {
    const base = c.getAttribute("aria-describedby");
    if (base) c.dataset.baseDescribedby = base;
  });

  // przycisk Wstecz (bfcache): nie pokazuj danych poprzedniej sesji po wylogowaniu
  window.addEventListener("pageshow", (event) => {
    if (event.persisted && !state.session) {
      resetToLogin("");
    }
  });

  loadTranslations().then(() => {
    resetMediaPlayers();
    resetJobUI();
    renderAll();
  });
})();
