"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const L = require("../../src/gui/logic.js");

const GUI = path.join(__dirname, "..", "..", "src", "gui");

test("formaty: tylko MP4, MOV, MP3 (bez wielkości liter)", () => {
  for (const name of ["a.mp4", "a.MOV", "a.Mp3"]) {
    assert.equal(L.validateFileInfo({ name, size: 10 }).ok, true, name);
  }
  for (const name of ["a.mkv", "a.webm", "a.wav", "a.avi", "a", "a.json"]) {
    const r = L.validateFileInfo({ name, size: 10 });
    assert.equal(r.ok, false, name);
    assert.equal(r.key, "err_file_format");
  }
});

test("pusty plik i za duży plik", () => {
  assert.equal(L.validateFileInfo({ name: "a.mp4", size: 0 }).key, "err_file_empty");
  assert.equal(L.validateFileInfo({ name: "a.mp4", size: 3 * 1024 ** 3 }).key, "err_file_too_big");
});

test("plik wymagany przy wysyłce, opcjonalny przy wyborze", () => {
  assert.equal(L.validateFileInfo(null).ok, true);
  assert.equal(L.validateFileRequired(null).key, "err_file_missing");
});

test("retencja 5-30, tylko liczby całkowite", () => {
  for (const ok of ["5", "14", "30", " 7 "]) assert.equal(L.validateRetentionValue(ok).ok, true, ok);
  for (const bad of ["4", "31", "", "abc", "5.5", "-1"]) {
    assert.equal(L.validateRetentionValue(bad).ok, false, bad);
  }
});

test("zakres nie może być pusty", () => {
  assert.equal(L.validateScopeList([]).key, "err_scope_empty");
  assert.equal(L.validateScopeList(["face"]).ok, true);
});

test("język pl/en", () => {
  assert.equal(L.validateLanguage("pl"), true);
  assert.equal(L.validateLanguage("en"), true);
  assert.equal(L.validateLanguage("de"), false);
});

test("polling kończy się po statusie, nie po postępie", () => {
  for (const s of ["review", "published", "rejected", "error"]) assert.equal(L.isPollingDone(s), true, s);
  for (const s of ["queued", "running", undefined]) assert.equal(L.isPollingDone(s), false, String(s));
});

test("warnings: znane kody i ogólny fallback", () => {
  const e = L.warningEntries(["plates_inactive", "audio_stub", "txt_inactive", "xyz"]);
  assert.deepEqual(e.map((x) => x.key), [
    "warn_plates_inactive",
    "warn_audio_stub",
    "warn_txt_inactive",
    "warn_unknown",
  ]);
  assert.equal(e[3].code, "xyz");
  assert.deepEqual(L.warningEntries(undefined), []);
});

test("restore: klasyfikacja błędów i brak sukcesu bez potwierdzenia", () => {
  assert.equal(L.classifyRestoreError(403, "totp_wait_next_code"), "err_totp_wait_next_code");
  assert.equal(L.classifyRestoreError(403, "role_denied"), "err_restore_role");
  assert.equal(L.classifyRestoreError(403, "totp_invalid"), "err_restore_totp");
  assert.equal(L.classifyRestoreError(501, "restore_unavailable"), "err_restore_unavailable");
  assert.equal(L.classifyRestoreError(401, null), "err_session_expired");
  assert.equal(L.isRestoreConfirmed(200, { restored: true }), true);
  assert.equal(L.isRestoreConfirmed(200, { restored: false }), false);
  assert.equal(L.isRestoreConfirmed(200, null), false);
  assert.equal(L.isRestoreConfirmed(501, { restored: true }), false);
});

test("zakładki: strzałki z zawijaniem, Home, End", () => {
  assert.equal(L.nextTabIndex("ArrowRight", 1, 2), 0);
  assert.equal(L.nextTabIndex("ArrowLeft", 0, 2), 1);
  assert.equal(L.nextTabIndex("Home", 1, 3), 0);
  assert.equal(L.nextTabIndex("End", 0, 3), 2);
  assert.equal(L.nextTabIndex("a", 0, 3), null);
});

test("format i procent", () => {
  assert.equal(L.format("Plik {ext}", { ext: ".avi" }), "Plik .avi");
  assert.equal(L.clampPercent(140), 100);
  assert.equal(L.clampPercent("x"), 0);
});

// ---- Testy Zadania 1 -------------------------------------------------------------------

test("computeVideoContentRect: dopasowanie proporcji (pasy poziome i pionowe)", () => {
  const vert = L.computeVideoContentRect(1600, 900, 1080, 1920);
  assert.equal(vert.height, 900);
  assert.equal(Math.round(vert.width), 506);
  assert.equal(Math.round(vert.offsetX), 547);
  assert.equal(vert.offsetY, 0);

  const wide = L.computeVideoContentRect(1000, 1000, 2000, 1000);
  assert.equal(wide.width, 1000);
  assert.equal(wide.height, 500);
  assert.equal(wide.offsetX, 0);
  assert.equal(wide.offsetY, 250);
});

test("bboxToCanvasRect i canvasDragToBbox: przeliczanie współrzędnych z uwzględnieniem pasów", () => {
  const rect = { offsetX: 200, offsetY: 0, width: 600, height: 400 };
  const px = L.bboxToCanvasRect([0.5, 0.25, 0.2, 0.5], rect);
  assert.deepEqual(px, { x: 500, y: 100, w: 120, h: 200 });

  const bbox = L.canvasDragToBbox(150, 100, 500, 300, rect);
  assert.deepEqual(bbox, [0, 0.25, 0.5, 0.5]);

  assert.equal(L.canvasDragToBbox(250, 100, 252, 102, rect), null);
});

test("getActiveVideoDetections: filtruje po czasie, odrzuca audio i status rejected", () => {
  const list = [
    { id: "v1", type: "face", start_ms: 1000, end_ms: 3000, bbox: [0.1, 0.1, 0.2, 0.2], status: "auto" },
    { id: "v2", type: "plate", start_ms: 1000, end_ms: 3000, bbox: [0.2, 0.2, 0.1, 0.1], status: "rejected" },
    { id: "a1", type: "speech_pii", start_ms: 1000, end_ms: 3000, bbox: null, status: "auto" },
    { id: "v3", type: "text", start_ms: 3500, end_ms: 5000, bbox: [0.3, 0.3, 0.1, 0.1], status: "manual" },
  ];
  assert.deepEqual(L.getActiveVideoDetections(list, 2000).map((d) => d.id), ["v1"]);
  assert.deepEqual(L.getActiveVideoDetections(list, 3500).map((d) => d.id), ["v3"]);
  assert.deepEqual(L.getActiveVideoDetections(list, 500), []);
});

test("filterAndSortDetections: filtrowanie po typie i statusie oraz sortowanie po czasie", () => {
  const list = [
    { id: "v2", type: "plate", start_ms: 5000, end_ms: 6000, status: "rejected" },
    { id: "a1", type: "speech_pii", start_ms: 1000, end_ms: 2000, status: "auto" },
    { id: "v1", type: "face", start_ms: 3000, end_ms: 4000, status: "manual" },
  ];
  const sortedAll = L.filterAndSortDetections(list, { type: "all", status: "all" });
  assert.deepEqual(sortedAll.map((d) => d.id), ["a1", "v1", "v2"]);

  const activeOnly = L.filterAndSortDetections(list, { type: "all", status: "active" });
  assert.deepEqual(activeOnly.map((d) => d.id), ["a1", "v1"]);

  const onlyPlate = L.filterAndSortDetections(list, { type: "plate", status: "all" });
  assert.deepEqual(onlyPlate.map((d) => d.id), ["v2"]);
});

test("validateManualMaskInput: poprawne dane oraz błędy współrzędnych i czasu", () => {
  const ok = L.validateManualMaskInput(
    { type: "face", xPct: "10", yPct: "20", wPct: "30", hPct: "40", startSec: "1.5", endSec: "4.0" },
    10000
  );
  assert.equal(ok.ok, true);
  assert.deepEqual(ok.payload, {
    type: "face",
    start_ms: 1500,
    end_ms: 4000,
    bbox: [0.1, 0.2, 0.3, 0.4],
    label: null,
  });

  const badW = L.validateManualMaskInput(
    { type: "plate", xPct: "80", yPct: "10", wPct: "25", hPct: "10", startSec: "0", endSec: "2" },
    10000
  );
  assert.equal(badW.ok, false);
  assert.equal(badW.errors.wPct, "err_mask_dim_w");

  const badTime = L.validateManualMaskInput(
    { type: "text", xPct: "10", yPct: "10", wPct: "10", hPct: "10", startSec: "5", endSec: "5" },
    10000
  );
  assert.equal(badTime.ok, false);
  assert.equal(badTime.errors.endSec, "err_mask_time_order");
});

test("getPublishBlockReason: blokada przy nieaktualnym podglądzie i podczas renderu", () => {
  assert.equal(L.getPublishBlockReason({ jobId: null }), "publish_disabled_no_job");
  assert.equal(
    L.getPublishBlockReason({ jobId: "job_1", jobStatus: "review", previewStale: true, isRendering: false }),
    "publish_disabled_stale"
  );
  assert.equal(
    L.getPublishBlockReason({ jobId: "job_1", jobStatus: "review", previewStale: false, isRendering: true }),
    "publish_disabled_rendering"
  );
  assert.equal(
    L.getPublishBlockReason({ jobId: "job_1", jobStatus: "review", previewStale: false, isRendering: false }),
    null
  );
});

// ---- Testy Zadania 2 (raport pliku) ----------------------------------------------------

test("formatReportNumber: formatowanie liczb oraz bezpieczny fallback dla braków", () => {
  assert.equal(L.formatReportNumber(0), "0");
  assert.equal(L.formatReportNumber(42), "42");
  assert.equal(L.formatReportNumber(12345), "12\u00a0345");
  assert.equal(L.formatReportNumber(undefined), "–");
  assert.equal(L.formatReportNumber(null), "–");
  assert.equal(L.formatReportNumber(""), "–");
  assert.equal(L.formatReportNumber("abc"), "–");
});

test("buildReportRows: pełny raport, częściowy raport i puste wejścia", () => {
  assert.deepEqual(L.buildReportRows(null), []);
  assert.deepEqual(L.buildReportRows([]), []);
  assert.deepEqual(L.buildReportRows({}), []);

  const full = L.buildReportRows({
    file: "wywiad.mp4",
    faces: 3,
    plates: 1,
    text: 2,
    speech: 4,
    anonymized_total: 10,
  });
  assert.deepEqual(full, [
    { key: "report_file", value: "wywiad.mp4" },
    { key: "report_faces", value: "3" },
    { key: "report_plates", value: "1" },
    { key: "report_text", value: "2" },
    { key: "report_speech", value: "4" },
    { key: "report_total", value: "10" },
  ]);

  const partial = L.buildReportRows({ file: "audio.mp3", speech: 5 });
  assert.deepEqual(partial, [
    { key: "report_file", value: "audio.mp3" },
    { key: "report_faces", value: "–" },
    { key: "report_plates", value: "–" },
    { key: "report_text", value: "–" },
    { key: "report_speech", value: "5" },
    { key: "report_total", value: "–" },
  ]);
});

test("buildReportFilename: bezpieczna nazwa pliku JSON bez znaków ścieżki", () => {
  assert.equal(L.buildReportFilename("job_123"), "raport_job_123.json");
  assert.equal(L.buildReportFilename("../evil/id?"), "raport____evil_id_.json");
  assert.equal(L.buildReportFilename(""), "raport_zadanie.json");
  assert.equal(L.buildReportFilename(null), "raport_zadanie.json");
});

// ---- Testy Zadania 3 (logowanie i sesja) -----------------------------------------------

test("classifyLoginError: mapowanie błędów bez zdradzania błędnego pola", () => {
  assert.equal(L.classifyLoginError(401, "invalid_credentials"), "err_login_invalid");
  assert.equal(L.classifyLoginError(401, "totp_invalid"), "err_login_invalid");
  assert.equal(L.classifyLoginError(403, "account_locked"), "err_login_locked");
  assert.equal(L.classifyLoginError(403, "totp_wait_next_code"), "err_totp_wait_next_code");
  assert.equal(L.classifyLoginError(429, null), "err_login_rate_limit");
  assert.equal(L.classifyLoginError(500, null), "err_login_generic");
});

test("buildSessionExpiredInfo: zachowanie kontekstu działania użytkownika", () => {
  assert.deepEqual(L.buildSessionExpiredInfo(null), {
    key: "err_session_expired",
    params: null,
  });
  assert.deepEqual(L.buildSessionExpiredInfo({ lastAction: "pobieranie raportu" }), {
    key: "err_session_expired_ctx",
    params: { action: "pobieranie raportu" },
  });
});

test("createInitialUiState: pełne wyczyszczenie stanu po wylogowaniu", () => {
  const clean = L.createInitialUiState(60000);
  assert.equal(clean.session, null);
  assert.equal(clean.jobId, null);
  assert.equal(clean.jobStatus, null);
  assert.equal(clean.previewUrl, null);
  assert.equal(clean.reportData, null);
  assert.deepEqual(clean.detections, []);
  assert.equal(clean.isDrawingMode, false);
  assert.equal(clean.lastAction, null);
  assert.equal(clean.durationMs, 60000);
});

test("logowanie: poprawne atrybuty autocomplete w index.html", () => {
  const html = fs.readFileSync(path.join(GUI, "index.html"), "utf8");
  assert.match(html, /id="input-login"[^>]*autocomplete="username"/);
  assert.match(html, /id="input-password"[^>]*autocomplete="current-password"/);
  assert.match(html, /id="input-totp"[^>]*autocomplete="one-time-code"/);
});

// ---- Testy graniczne Zadania 5 ---------------------------------------------------------

test("graniczne: puste listy i wartości null/undefined", () => {
  assert.deepEqual(L.getActiveVideoDetections([], 1000), []);
  assert.deepEqual(L.getActiveVideoDetections(null, 1000), []);
  assert.deepEqual(L.filterAndSortDetections([], { type: "all", status: "all" }), []);
  assert.deepEqual(L.filterAndSortDetections(undefined, { type: "face", status: "active" }), []);
  assert.deepEqual(L.buildReportRows(null), []);
  assert.deepEqual(L.buildReportRows(undefined), []);
  assert.deepEqual(L.warningEntries([]), []);
});

test("graniczne: bbox na brzegu kadru i przycinanie rysowania poza obszarem wideo", () => {
  const rect = { offsetX: 100, offsetY: 50, width: 400, height: 200 };
  assert.deepEqual(L.bboxToCanvasRect([0, 0, 1, 1], rect), { x: 100, y: 50, w: 400, h: 200 });
  assert.deepEqual(L.bboxToCanvasRect([0.9, 0.9, 0.1, 0.1], rect), { x: 460, y: 230, w: 40, h: 20 });
  assert.deepEqual(L.canvasDragToBbox(-50, -50, 900, 900, rect), [0, 0, 1, 1]);

  const fullMask = L.validateManualMaskInput(
    { type: "face", xPct: "0", yPct: "0", wPct: "100", hPct: "100", startSec: "0", endSec: "1" },
    5000
  );
  assert.equal(fullMask.ok, true);
  assert.deepEqual(fullMask.payload.bbox, [0, 0, 1, 1]);
});

test("graniczne: czasy równe (start_ms === end_ms, granice przedziału, sortowanie)", () => {
  const list = [
    { id: "item_b", type: "face", start_ms: 2000, end_ms: 2000, bbox: [0.1, 0.1, 0.2, 0.2], status: "auto" },
    { id: "item_a", type: "plate", start_ms: 2000, end_ms: 4000, bbox: [0.2, 0.2, 0.2, 0.2], status: "auto" },
  ];
  assert.deepEqual(L.getActiveVideoDetections(list, 2000).map((d) => d.id), ["item_b", "item_a"]);
  assert.deepEqual(L.getActiveVideoDetections(list, 4000).map((d) => d.id), ["item_a"]);
  assert.deepEqual(L.getActiveVideoDetections(list, 1999), []);
  assert.deepEqual(L.filterAndSortDetections(list, { type: "all", status: "all" }).map((d) => d.id), [
    "item_a",
    "item_b",
  ]);

  const eqTime = L.validateManualMaskInput(
    { type: "text", xPct: "10", yPct: "10", wPct: "10", hPct: "10", startSec: "2", endSec: "2" },
    10000
  );
  assert.equal(eqTime.ok, false);
  assert.equal(eqTime.errors.endSec, "err_mask_time_order");
});

test("graniczne: filmy w pionie (9:16) oraz zerowe wymiary kontenera", () => {
  const vert = L.computeVideoContentRect(800, 800, 1080, 1920);
  assert.equal(vert.height, 800);
  assert.equal(Math.round(vert.width), 450);
  assert.equal(Math.round(vert.offsetX), 175);
  assert.equal(vert.offsetY, 0);

  assert.deepEqual(L.computeVideoContentRect(0, 500, 1920, 1080), { offsetX: 0, offsetY: 0, width: 0, height: 0 });
  assert.deepEqual(L.computeVideoContentRect(800, 600, 0, 0), { offsetX: 0, offsetY: 0, width: 800, height: 600 });
});

test("GUI: brak alert(), confirm(), prompt()", () => {
  const app = fs.readFileSync(path.join(GUI, "app.js"), "utf8");
  assert.doesNotMatch(app, /\b(alert|confirm|prompt)\s*\(/);
});

// ---- Testy słownika, bezpieczeństwa i formatowania plików ------------------------------

test("słownik: każdy klucz użyty w kodzie i HTML istnieje, brak angielskich nazw statusów", () => {
  const dict = JSON.parse(fs.readFileSync(path.join(GUI, "i18n_pl.json"), "utf8"));
  const html = fs.readFileSync(path.join(GUI, "index.html"), "utf8");
  const app = fs.readFileSync(path.join(GUI, "app.js"), "utf8");
  const logic = fs.readFileSync(path.join(GUI, "logic.js"), "utf8");
  const keys = new Set();
  for (const m of html.matchAll(/data-i18n="([^"]+)"/g)) keys.add(m[1]);
  for (const m of (app + logic).matchAll(/["'`]((?:err|msg|warn|status_msg|job_status|det|report|publish_disabled)_[a-z_]+)["'`]/g)) {
    keys.add(m[1]);
  }
  for (const k of keys) assert.ok(k in dict, `brak klucza ${k}`);
  for (const [k, v] of Object.entries(dict)) {
    if (k.startsWith("job_status_")) assert.doesNotMatch(v, /\((queued|running|review|published|rejected|error)\)/, k);
  }
});

test("GUI: bez innerHTML, bez localStorage, bez domyślnych danych logowania", () => {
  const app = fs.readFileSync(path.join(GUI, "app.js"), "utf8");
  const html = fs.readFileSync(path.join(GUI, "index.html"), "utf8");
  const dict = fs.readFileSync(path.join(GUI, "i18n_pl.json"), "utf8");
  assert.doesNotMatch(app, /innerHTML|outerHTML|insertAdjacentHTML/);
  assert.doesNotMatch(app, /localStorage|sessionStorage/);
  assert.doesNotMatch(html + dict, /haslo123|123456|value="admin"/);
  assert.doesNotMatch(app + html + dict, /\.mkv|\.webm|\.wav|MKV|WEBM|WAV/i);
});

test("pliki GUI kończą się znakiem nowej linii", () => {
  for (const f of ["index.html", "app.js", "logic.js", "i18n_pl.json", "styles.css"]) {
    assert.ok(fs.readFileSync(path.join(GUI, f), "utf8").endsWith("\n"), f);
  }
});