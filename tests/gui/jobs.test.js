"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const L = require("../../src/gui/logic.js");
const pl = require("../../src/gui/i18n_pl.json");
const source = (file) => fs.readFileSync(path.join(__dirname, "../../src/gui", file), "utf8");
const html = source("index.html");
const job = {
  job_id: "a", display_name: "<img onerror=alert(1) src=x>.mp4", created_at: 1700000000,
  progress: 32, warnings: ["audio_stub"], status: "running",
};

test("Lista: 5 s tylko dla aktywnych zadań, polskie statusy i właściwy widok", () => {
  assert.equal(L.jobsRefreshDelay([]), null);
  for (const status of ["queued", "running", "published", "review", "error", "rejected"]) {
    const active = ["queued", "running"].includes(status);
    assert.equal(L.jobsRefreshDelay([{ status: "error" }, { status }]), active ? 5000 : null);
    assert.equal(L.jobView(status), active ? "progress" :
      ["review", "published"].includes(status) ? "review" : "details");
    assert.ok(pl[L.jobStatusKey(status)]);
  }
  assert.equal(L.jobsRefreshDelay([{ status: "unknown" }]), null);
});

test("Ogłoszenia dotyczą zmian statusu, nie postępu ani nowych wierszy", () => {
  const done = { ...job, status: "review" };
  assert.deepEqual(L.changedJobs([job], [{ ...job, progress: 88 }]), []);
  assert.deepEqual(L.changedJobs([job], [{ ...job, job_id: "b" }, done]), [done]);
});

test("Błąd zadania preferuje niepuste message_pl", () => {
  for (const message_pl of [null, undefined, "", " ", 42]) {
    assert.equal(L.messagePl({ message_pl }, "ogólny"), "ogólny");
  }
  assert.equal(L.messagePl({ message_pl: "Opis" }, "ogólny"), "Opis");
});

test("Mysz i klawiatura: zgodne typy, domyślnie twarz", () => {
  const bbox = [0, 0, 0.5, 0.5];
  assert.equal(L.drawnMask(undefined, bbox, 0, 5000).type, "face");
  const select = html.match(/<select id="mask-type"[^>]*>[\s\S]*?<\/select>/)[0];
  assert.match(select, /form="manual-mask-form"/);
  assert.match(select, /value="face"[^>]*selected/);
  for (const type of ["face", "plate", "text"]) {
    assert.ok(select.includes(`value="${type}" data-i18n="type_${type}"`) && pl[`type_${type}`]);
    const input = { type, xPct: 0, yPct: 0, wPct: 50, hPct: 50, startSec: 1, endSec: 4 };
    const drawn = L.drawnMask(type, bbox, 1000, 4000);
    assert.equal(drawn.type, type);
    assert.deepEqual(drawn, L.validateManualMaskInput(input, 4000).payload);
  }
});

test("Dostępność: cel logowania, nagłówki tabeli i region zmian", () => {
  assert.match(html, /id="skip-link" href="#login-screen"/);
  assert.match(html, /id="login-screen" tabindex="-1"/);
  assert.match(html, /id="jobs-live"[^>]*aria-live="polite"/);
  const table = html.match(/<table id="jobs-table"[\s\S]*?<\/table>/)[0];
  assert.equal(table.match(/<th scope="col"/g).length, 6);
});

// Minimalny DOM i kontrolowany zegar: uruchamiamy rzeczywiste handlery bez przeglądarki.
const flush = () => new Promise((resolve) => setImmediate(resolve));
async function login(respond) {
  const nodes = new Map();
  const timers = new Map();
  const calls = [];
  function element(tag) {
    return {
      tag, children: [], dataset: {}, events: {}, value: "", style: {},
      classList: { toggle() {} },
      set innerHTML(_) { assert.fail("Nie wolno interpretować HTML"); },
      get firstChild() { return this.children[0]; },
      appendChild(child) { this.children.push(child); },
      removeChild(child) { this.children.splice(this.children.indexOf(child), 1); },
      setAttribute(key, value) { this[key] = value; },
      getAttribute(key) { return this[key]; },
      addEventListener(key, fn) { this.events[key] = fn; },
      contains() { return false; }, getContext() { return null; },
      focus() {}, reset() {}, pause() {}, load() {}, removeAttribute() {},
    };
  }
  for (const [, tag, id, attrs] of html.matchAll(/<(\w+)[^>]*\bid="([^"]+)"([^>]*)>/g)) {
    const node = element(tag);
    node.dataset.i18nAria = attrs.match(/data-i18n-aria="([^"]+)"/)?.[1];
    nodes.set(id, node);
  }
  const $ = (id) => nodes.get(id);
  const document = {
    getElementById: $, createElement: element, createTextNode: String,
    querySelectorAll: (q) => q === "[data-i18n-aria]" ?
      [...nodes.values()].filter((node) => node.dataset.i18nAria) : [],
  };
  vm.runInNewContext(source("app.js"), {
    document, window: { GuiLogic: L, addEventListener() {} },
    setTimeout(fn, delay) { timers.set(fn, delay); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    requestAnimationFrame() { return 1; }, cancelAnimationFrame() {},
    async fetch(url, options) {
      if (url === "/static/i18n_pl.json") return Response.json(pl);
      if (url === "/auth/login") return Response.json({ token: "test", role: "editor" });
      calls.push(url);
      return respond(url, options);
    },
  });
  await flush();
  await $("login-form").events.submit({ preventDefault() {} });
  await flush();
  return { $, calls, timers, open: () => $("jobs-body").firstChild.children[5].firstChild.events.click() };
}

test("Logowanie → Zadania: textContent dla <img onerror>, zmiana statusu i koniec odświeżania", async () => {
  let status = "running";
  const { $, timers, calls } = await login(() => Response.json([{ ...job, status }]));
  assert.deepEqual(calls, ["/jobs"]);
  assert.equal($("skip-link").hash, "jobs-screen");
  assert.equal($("preview-video")["aria-label"], pl.preview_region_label);
  assert.equal($("preview-audio")["aria-label"], pl.preview_audio_label);
  const cells = $("jobs-body").firstChild.children;
  assert.equal(cells[0].scope, "row");
  assert.equal(cells[0].textContent, job.display_name);
  assert.equal(cells[0].children.length, 0);
  assert.deepEqual(cells.slice(1, 5).map((c) => c.textContent),
    [pl.job_status_running, "32%", new Date(job.created_at * 1000).toLocaleString("pl-PL"), "1"]);
  assert.deepEqual([...timers.values()], [5000]);
  status = "review";
  await [...timers.keys()][0]();
  assert.equal(timers.size, 0);
  assert.ok($("jobs-live").textContent.includes(pl.job_status_review));
});

test("Lista: brak sieci, ponowienie, brak zadań, 401 i powrót do logowania", async () => {
  let code = 0;
  const { $, timers } = await login(() => {
    if (!code) throw Error();
    return Response.json([], { status: code });
  });
  assert.equal($("global-status").textContent, pl.err_network);
  code = 200;
  await $("btn-refresh").events.click();
  assert.equal($("jobs-empty").hidden, false);
  assert.equal(timers.size, 0);
  code = 401;
  await $("btn-refresh").events.click();
  assert.equal($("login-screen").hidden, false);
  assert.equal($("skip-link").hash, "login-screen");
});

test("Otwórz: postęp → powód błędu z GET /jobs/{id}", async () => {
  const { $, open, timers } = await login((url) => Response.json(url === "/jobs" ? [job] :
    { status: "error", message_pl: "Błąd pliku" }));
  open();
  assert.equal($("job-progress-bar").value, 32);
  await flush();
  assert.equal($("global-status").textContent, "Błąd pliku");
  assert.equal(timers.size, 0);
});

test("Opublikowane MP3: przegląd bez edycji i powrót do listy", async () => {
  const audio = { ...job, display_name: "audio.mp3", status: "published" };
  const { $, open } = await login((url) => {
    if (url === "/jobs") return Response.json([audio]);
    if (url.endsWith("/detections")) return Response.json([]);
    if (url.endsWith("/preview-link")) return Response.json({ url: "/preview/audio" });
    return Response.json(audio);
  });
  open();
  await flush();
  assert.equal($("preview-audio").src, "/preview/audio");
  assert.equal($("mask-type").disabled, true);
  $("btn-jobs").events.click();
  await flush();
  assert.equal($("jobs-screen").hidden, false);
  $("btn-new").events.click();
  assert.equal($("job-config-form").hidden, false);
  assert.equal($("btn-new").hidden, true);
});

test("POST /detections przenosi typ z selektora dla obu sposobów dodania", async () => {
  const review = { ...job, status: "review" };
  const types = [];
  const { $, open } = await login((url, options) => {
    if (url === "/jobs") return Response.json([review]);
    if (url.endsWith("/preview-link")) return Response.json({ url: "/preview/a" });
    if (url === "/jobs/a/detections") {
      if (options.method !== "POST") return Response.json([]);
      const mask = JSON.parse(options.body);
      types.push(mask.type);
      return Response.json({ ...mask, status: "manual", id: types.length });
    }
    return Response.json(review);
  });
  open();
  await flush();
  const canvas = $("bbox-canvas");
  canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100 });
  canvas.setPointerCapture = canvas.releasePointerCapture = () => {};
  $("mask-type").value = "plate";
  $("btn-toggle-draw").events.click();
  canvas.events.pointerdown({ clientX: 0, clientY: 0 });
  canvas.events.pointermove({ clientX: 25, clientY: 25 });
  await canvas.events.pointerup({});
  $("btn-toggle-mask-form").events.click();
  $("mask-type").value = "text";
  for (const field of ["x", "y", "w", "h"]) $(`mask-${field}`).value = "10";
  await $("manual-mask-form").events.submit({ preventDefault() {} });
  assert.deepEqual(types, ["plate", "text"]);
});

test("Otwórz i render: ponowne pobranie wykryć, raportu i podglądu", async () => {
  let total = 1;
  const review = { ...job, status: "review", preview_stale: true };
  const { $, open, calls } = await login((url) => {
    if (url === "/jobs") return Response.json([review]);
    if (url.endsWith("/report")) return Response.json({ anonymized_total: total });
    if (url.endsWith("/preview-link")) return Response.json({ url: `/preview/${total}` });
    if (url.endsWith("/detections")) return Response.json(Array.from({ length: total },
      (_, id) => ({ id, type: "face", status: "auto", start_ms: 0, end_ms: 500 })));
    return Response.json(review);
  });
  open();
  await flush();
  assert.equal($("skip-link").hash, "main-workspace");
  assert.equal($("report-tbody").children.at(-1).children[1].textContent, "1");
  total = 2;
  await $("btn-apply-render").events.click();
  await flush();
  assert.deepEqual(calls.slice(-5), ["/jobs/a/render", "/jobs/a", "/jobs/a/detections",
    "/jobs/a/report", "/jobs/a/preview-link"]);
  assert.equal($("report-tbody").children.at(-1).children[1].textContent, "2");
  assert.equal($("detections-list").children.length, 2);
  assert.equal($("preview-video").src, "/preview/2");
  assert.equal($("btn-approve-job").disabled, true);
});
