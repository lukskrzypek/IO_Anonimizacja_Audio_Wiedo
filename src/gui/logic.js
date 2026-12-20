/* Czyste funkcje logiki GUI (bez DOM). Testowane przez `node --test tests/gui/logic.test.js`.
   W przeglądarce dostępne jako window.GuiLogic; w Node jako module.exports. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.GuiLogic = api;
  }
})(typeof self !== "undefined" ? self : this, function () {
  const ALLOWED_EXTENSIONS = [".mp4", ".mov", ".mp3"];
  const MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024;
  const RETENTION_MIN = 5;
  const RETENTION_MAX = 30;
  const LANGUAGES = ["pl", "en"];
  // Statusy, po których przestajemy odpytywać GET /jobs/{id}.
  const POLL_STOP_STATUSES = ["review", "published", "rejected", "error"];
  const KNOWN_WARNINGS = ["plates_inactive", "audio_stub", "video_stub", "txt_inactive"];
  const VIDEO_DET_TYPES = ["face", "plate", "text"];
  const AUDIO_DET_TYPES = ["speech_pii", "voice"];

  const REPORT_FIELDS = [
    { field: "file", key: "report_file", isNumber: false },
    { field: "faces", key: "report_faces", isNumber: true },
    { field: "plates", key: "report_plates", isNumber: true },
    { field: "text", key: "report_text", isNumber: true },
    { field: "speech", key: "report_speech", isNumber: true },
    { field: "anonymized_total", key: "report_total", isNumber: true },
  ];

  function extensionOf(name) {
    const idx = String(name).lastIndexOf(".");
    return idx !== -1 ? String(name).slice(idx).toLowerCase() : "";
  }

  /** @returns {{ok: boolean, key?: string, params?: object}} klucz komunikatu w i18n_pl.json */
  function validateFileInfo(file) {
    if (!file) return { ok: true };
    const ext = extensionOf(file.name);
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      return { ok: false, key: "err_file_format", params: { ext: ext || "brak rozszerzenia" } };
    }
    if (file.size === 0) return { ok: false, key: "err_file_empty" };
    if (file.size > MAX_FILE_BYTES) return { ok: false, key: "err_file_too_big" };
    return { ok: true };
  }

  /** Plik jest wymagany przy wysyłce (nie przy samym wyborze). */
  function validateFileRequired(file) {
    if (!file) return { ok: false, key: "err_file_missing" };
    return validateFileInfo(file);
  }

  function validateRetentionValue(raw) {
    const text = String(raw === undefined || raw === null ? "" : raw).trim();
    const val = Number(text);
    if (!text || !Number.isInteger(val) || val < RETENTION_MIN || val > RETENTION_MAX) {
      return { ok: false, key: "err_retention" };
    }
    return { ok: true, value: val };
  }

  function validateScopeList(list) {
    if (!Array.isArray(list) || list.length === 0) return { ok: false, key: "err_scope_empty" };
    return { ok: true };
  }

  function validateLanguage(value) {
    return LANGUAGES.includes(value);
  }

  function isPollingDone(status) {
    return POLL_STOP_STATUSES.includes(status);
  }

  function jobView(status) {
    if (status === "queued" || status === "running") return "progress";
    if (status === "review" || status === "published") return "review";
    return "details";
  }

  function jobStatusKey(status) {
    return isPollingDone(status) || jobView(status) === "progress"
      ? `job_status_${status}` : "job_status_unknown";
  }

  function jobsRefreshDelay(jobs) {
    return jobs.some((job) => jobView(job.status) === "progress") ? 5000 : null;
  }

  function changedJobs(previous, jobs) {
    const statuses = new Map(previous.map((job) => [job.job_id, job.status]));
    return jobs.filter((job) => statuses.has(job.job_id) && statuses.get(job.job_id) !== job.status);
  }

  function messagePl(data, fallback) {
    return typeof data?.message_pl === "string" && data.message_pl.trim() ? data.message_pl : fallback;
  }

  function drawnMask(type, bbox, startMs, durationMs) {
    const endMs = Math.min(startMs + 4000, durationMs);
    return {
      type: VIDEO_DET_TYPES.includes(type) ? type : "face",
      start_ms: startMs,
      end_ms: endMs > startMs ? endMs : startMs + 500,
      bbox,
      label: null,
    };
  }

  function clampPercent(progress) {
    const n = Number(progress);
    if (!Number.isFinite(n)) return 0;
    return Math.max(0, Math.min(100, Math.round(n)));
  }

  /** Klucze komunikatów dla listy `warnings` z API; nieznane kody dostają klucz ogólny. */
  function warningEntries(codes) {
    if (!Array.isArray(codes)) return [];
    return codes.map((code) =>
      KNOWN_WARNINGS.includes(code)
        ? { key: "warn_" + code, code }
        : { key: "warn_unknown", code: String(code) }
    );
  }

  /** Klucz komunikatu dla błędów logowania (/auth/login). Nie zdradza, które pole jest błędne. */
  function classifyLoginError(status, code) {
    if (code === "account_locked") return "err_login_locked";
    if (code === "totp_wait_next_code") return "err_totp_wait_next_code";
    if (status === 429) return "err_login_rate_limit";
    if (status === 401 || status === 403 || code === "invalid_credentials" || code === "totp_invalid") {
      return "err_login_invalid";
    }
    return "err_login_generic";
  }

  /** Klucz komunikatu dla odpowiedzi restore, która nie jest sukcesem. */
  function classifyRestoreError(status, code) {
    if (status === 401) return "err_session_expired";
    if (status === 501) return "err_restore_unavailable";
    if (code === "totp_wait_next_code") return "err_totp_wait_next_code";
    if (status === 403) {
      if (code === "role_denied") return "err_restore_role";
      if (code === "account_locked") return "err_account_locked";
      return "err_restore_totp";
    }
    return "err_restore_generic";
  }

  /**
   * Zwraca klucz i18n oraz parametry opisujące, co robił użytkownik w chwili wygaśnięcia sesji.
   */
  function buildSessionExpiredInfo(context) {
    if (!context || !context.lastAction) {
      return { key: "err_session_expired", params: null };
    }
    return {
      key: "err_session_expired_ctx",
      params: { action: String(context.lastAction) },
    };
  }

  /** Stan początkowy danych sesji/zadania używany przy starcie i czyszczeniu po wylogowaniu. */
  function createInitialUiState(defaultDurationMs) {
    return {
      session: null,
      jobId: null,
      jobStatus: null,
      previewStale: false,
      isRendering: false,
      selectedFile: null,
      detections: [],
      reportData: null,
      filterType: "all",
      filterStatus: "all",
      currentTimeMs: 0,
      durationMs: Number(defaultDurationMs) || 60000,
      selectedDetId: null,
      isAudioMode: false,
      previewUrl: null,
      previewRefreshCount: 0,
      isDrawingMode: false,
      dragStart: null,
      dragCurrent: null,
      lastAction: null,
    };
  }

  /** Sukces odzyskania tylko z potwierdzeniem API. */
  function isRestoreConfirmed(status, body) {
    return status === 200 && !!body && body.restored === true;
  }

  /** Nawigacja zakładek: ArrowLeft/Right z zawijaniem, Home, End. null = klawisz nieobsługiwany. */
  function nextTabIndex(key, current, count) {
    if (count <= 0) return null;
    if (key === "ArrowRight") return (current + 1) % count;
    if (key === "ArrowLeft") return (current - 1 + count) % count;
    if (key === "Home") return 0;
    if (key === "End") return count - 1;
    return null;
  }

  /** Podstawia {nazwa} w szablonie komunikatu. */
  function format(template, params) {
    return String(template).replace(/\{(\w+)\}/g, (m, name) =>
      params && name in params ? String(params[name]) : m
    );
  }

  // ---- Logika ekranu przeglądu (Zadanie 1) -----------------------------------------------

  function isAudioDetType(type) {
    return AUDIO_DET_TYPES.includes(type);
  }

  function computeVideoContentRect(containerW, containerH, videoW, videoH) {
    const cw = Number(containerW) || 0;
    const ch = Number(containerH) || 0;
    if (cw <= 0 || ch <= 0) {
      return { offsetX: 0, offsetY: 0, width: 0, height: 0 };
    }
    const vw = Number(videoW) || 0;
    const vh = Number(videoH) || 0;
    if (vw <= 0 || vh <= 0) {
      return { offsetX: 0, offsetY: 0, width: cw, height: ch };
    }
    const containerRatio = cw / ch;
    const videoRatio = vw / vh;
    let width = cw;
    let height = ch;
    let offsetX = 0;
    let offsetY = 0;
    if (videoRatio > containerRatio) {
      height = cw / videoRatio;
      offsetY = (ch - height) / 2;
    } else if (videoRatio < containerRatio) {
      width = ch * videoRatio;
      offsetX = (cw - width) / 2;
    }
    return { offsetX, offsetY, width, height };
  }

  function bboxToCanvasRect(bbox, contentRect) {
    if (!Array.isArray(bbox) || bbox.length !== 4 || !contentRect) return null;
    const [bx, by, bw, bh] = bbox.map(Number);
    if (![bx, by, bw, bh].every(Number.isFinite)) return null;
    if (contentRect.width <= 0 || contentRect.height <= 0) return null;
    return {
      x: contentRect.offsetX + bx * contentRect.width,
      y: contentRect.offsetY + by * contentRect.height,
      w: bw * contentRect.width,
      h: bh * contentRect.height,
    };
  }

  function canvasDragToBbox(startX, startY, endX, endY, contentRect) {
    if (!contentRect || contentRect.width <= 0 || contentRect.height <= 0) return null;
    const minX = contentRect.offsetX;
    const minY = contentRect.offsetY;
    const maxX = contentRect.offsetX + contentRect.width;
    const maxY = contentRect.offsetY + contentRect.height;

    const x1 = Math.max(minX, Math.min(maxX, Math.min(startX, endX)));
    const y1 = Math.max(minY, Math.min(maxY, Math.min(startY, endY)));
    const x2 = Math.max(minX, Math.min(maxX, Math.max(startX, endX)));
    const y2 = Math.max(minY, Math.min(maxY, Math.max(startY, endY)));

    if (x2 - x1 < 4 || y2 - y1 < 4) return null;

    const round4 = (n) => Math.round(n * 10000) / 10000;
    const x = round4((x1 - minX) / contentRect.width);
    const y = round4((y1 - minY) / contentRect.height);
    const w = round4((x2 - x1) / contentRect.width);
    const h = round4((y2 - y1) / contentRect.height);
    if (w <= 0 || h <= 0) return null;
    return [x, y, Math.min(1 - x, w), Math.min(1 - y, h)];
  }

  function getActiveVideoDetections(detections, timeMs) {
    if (!Array.isArray(detections)) return [];
    const t = Number(timeMs);
    if (!Number.isFinite(t)) return [];
    return detections.filter(
      (d) =>
        d &&
        d.status !== "rejected" &&
        !isAudioDetType(d.type) &&
        Array.isArray(d.bbox) &&
        d.bbox.length === 4 &&
        t >= Number(d.start_ms) &&
        t <= Number(d.end_ms)
    );
  }

  function filterAndSortDetections(detections, filters) {
    if (!Array.isArray(detections)) return [];
    const typeFilter = (filters && filters.type) || "all";
    const statusFilter = (filters && filters.status) || "all";

    return detections
      .filter((d) => {
        if (!d) return false;
        if (typeFilter !== "all" && d.type !== typeFilter) return false;
        if (statusFilter === "active") {
          if (d.status === "rejected") return false;
        } else if (statusFilter !== "all" && d.status !== statusFilter) {
          return false;
        }
        return true;
      })
      .slice()
      .sort((a, b) => {
        const diff = Number(a.start_ms || 0) - Number(b.start_ms || 0);
        if (diff !== 0) return diff;
        return String(a.id || "").localeCompare(String(b.id || ""));
      });
  }

  function validateManualMaskInput(raw, maxDurationMs) {
    const errors = {};
    const type = String((raw && raw.type) || "").trim();
    if (!VIDEO_DET_TYPES.includes(type)) {
      errors.type = "err_mask_type";
    }

    const parseNum = (v) => {
      const s = String(v === undefined || v === null ? "" : v).trim().replace(",", ".");
      if (!s) return NaN;
      return Number(s);
    };

    const xPct = parseNum(raw && raw.xPct);
    const yPct = parseNum(raw && raw.yPct);
    const wPct = parseNum(raw && raw.wPct);
    const hPct = parseNum(raw && raw.hPct);
    const startSec = parseNum(raw && raw.startSec);
    const endSec = parseNum(raw && raw.endSec);

    if (!Number.isFinite(xPct) || xPct < 0 || xPct >= 100) {
      errors.xPct = "err_mask_coord_x";
    }
    if (!Number.isFinite(yPct) || yPct < 0 || yPct >= 100) {
      errors.yPct = "err_mask_coord_y";
    }
    if (!Number.isFinite(wPct) || wPct <= 0 || wPct > 100 || (Number.isFinite(xPct) && xPct + wPct > 100.001)) {
      errors.wPct = "err_mask_dim_w";
    }
    if (!Number.isFinite(hPct) || hPct <= 0 || hPct > 100 || (Number.isFinite(yPct) && yPct + hPct > 100.001)) {
      errors.hPct = "err_mask_dim_h";
    }

    if (!Number.isFinite(startSec) || startSec < 0) {
      errors.startSec = "err_mask_time_start";
    }
    if (!Number.isFinite(endSec) || endSec <= 0) {
      errors.endSec = "err_mask_time_end";
    }
    if (Number.isFinite(startSec) && Number.isFinite(endSec) && startSec >= endSec) {
      errors.endSec = "err_mask_time_order";
    }

    const limitMs = Number(maxDurationMs);
    if (Number.isFinite(limitMs) && limitMs > 0 && Number.isFinite(endSec) && Math.round(endSec * 1000) > limitMs) {
      errors.endSec = "err_mask_time_exceeds";
    }

    if (Object.keys(errors).length > 0) {
      return { ok: false, errors };
    }

    const round4 = (n) => Math.round(n * 10000) / 10000;
    const x = round4(xPct / 100);
    const y = round4(yPct / 100);
    const w = round4(Math.min(1 - x, wPct / 100));
    const h = round4(Math.min(1 - y, hPct / 100));

    return {
      ok: true,
      payload: {
        type,
        start_ms: Math.round(startSec * 1000),
        end_ms: Math.round(endSec * 1000),
        bbox: [x, y, w, h],
        label: null,
      },
    };
  }

  function getPublishBlockReason(stateInfo) {
    if (!stateInfo || !stateInfo.jobId) return "publish_disabled_no_job";
    if (stateInfo.isRendering || stateInfo.jobStatus === "running" || stateInfo.jobStatus === "queued") {
      return "publish_disabled_rendering";
    }
    if (stateInfo.jobStatus !== "review") {
      return "publish_disabled_not_review";
    }
    if (stateInfo.previewStale) {
      return "publish_disabled_stale";
    }
    return null;
  }

  // ---- Logika raportu pliku (Zadanie 2) --------------------------------------------------

  function formatReportNumber(value) {
    if (value === undefined || value === null || value === "") return "–";
    const num = Number(value);
    if (!Number.isFinite(num)) return "–";
    return new Intl.NumberFormat("pl-PL").format(num);
  }

  function buildReportRows(report) {
    if (!report || typeof report !== "object" || Array.isArray(report)) return [];
    const hasAnyKnownField = REPORT_FIELDS.some(
      (def) => Object.prototype.hasOwnProperty.call(report, def.field) && report[def.field] !== undefined && report[def.field] !== null
    );
    if (!hasAnyKnownField) return [];
    return REPORT_FIELDS.map((def) => {
      const raw = report[def.field];
      if (!def.isNumber) {
        const text = typeof raw === "string" ? raw.trim() : "";
        return { key: def.key, value: text || "–" };
      }
      return { key: def.key, value: formatReportNumber(raw) };
    });
  }

  function buildReportFilename(jobId) {
    const safeId = String(jobId || "zadanie").replace(/[^a-zA-Z0-9_-]/g, "_");
    return `raport_${safeId || "zadanie"}.json`;
  }

  return {
    ALLOWED_EXTENSIONS,
    LANGUAGES,
    VIDEO_DET_TYPES,
    AUDIO_DET_TYPES,
    REPORT_FIELDS,
    extensionOf,
    validateFileInfo,
    validateFileRequired,
    validateRetentionValue,
    validateScopeList,
    validateLanguage,
    isPollingDone,
    jobView,
    jobStatusKey,
    jobsRefreshDelay,
    changedJobs,
    messagePl,
    drawnMask,
    clampPercent,
    warningEntries,
    classifyLoginError,
    classifyRestoreError,
    buildSessionExpiredInfo,
    createInitialUiState,
    isRestoreConfirmed,
    nextTabIndex,
    format,
    isAudioDetType,
    computeVideoContentRect,
    bboxToCanvasRect,
    canvasDragToBbox,
    getActiveVideoDetections,
    filterAndSortDetections,
    validateManualMaskInput,
    getPublishBlockReason,
    formatReportNumber,
    buildReportRows,
    buildReportFilename,
  };
});
