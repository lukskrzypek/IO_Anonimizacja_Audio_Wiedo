/* Czyste funkcje logiki GUI (bez DOM). Testowane przez `node --test tests/gui`.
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

  /** Klucz komunikatu dla odpowiedzi restore, która nie jest sukcesem. */
  function classifyRestoreError(status, code) {
    if (status === 401) return "err_session_expired";
    if (status === 501) return "err_restore_unavailable";
    if (status === 403) {
      if (code === "totp_wait_next_code") return "err_totp_wait_next_code";
      if (code === "role_denied") return "err_restore_role";
      if (code === "account_locked") return "err_account_locked";
      return "err_restore_totp";
    }
    return "err_restore_generic";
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

  return {
    ALLOWED_EXTENSIONS,
    LANGUAGES,
    extensionOf,
    validateFileInfo,
    validateFileRequired,
    validateRetentionValue,
    validateScopeList,
    validateLanguage,
    isPollingDone,
    clampPercent,
    warningEntries,
    classifyRestoreError,
    isRestoreConfirmed,
    nextTabIndex,
    format,
  };
});
