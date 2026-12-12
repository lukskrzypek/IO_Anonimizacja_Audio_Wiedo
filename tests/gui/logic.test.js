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

test("słownik: każdy klucz użyty w kodzie i HTML istnieje, brak angielskich nazw statusów", () => {
  const dict = JSON.parse(fs.readFileSync(path.join(GUI, "i18n_pl.json"), "utf8"));
  const html = fs.readFileSync(path.join(GUI, "index.html"), "utf8");
  const app = fs.readFileSync(path.join(GUI, "app.js"), "utf8");
  const logic = fs.readFileSync(path.join(GUI, "logic.js"), "utf8");
  const keys = new Set();
  for (const m of html.matchAll(/data-i18n="([^"]+)"/g)) keys.add(m[1]);
  for (const m of (app + logic).matchAll(/["'`]((?:err|msg|warn|status_msg|job_status|det|report)_[a-z_]+)["'`]/g)) {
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
