"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");

const ROOT = path.join(__dirname, "..", "..");
const GUI = path.join(ROOT, "src", "gui");

test("WCAG 2.4.1: istnieje link pominięcia bloków (skip link) do treści głównej", () => {
  const html = fs.readFileSync(path.join(GUI, "index.html"), "utf8");
  assert.match(html, /skip_to_main|Przejdź do/i);
  assert.match(html, /<main\b/i);
});

test("WCAG 2.4.7: zdefiniowano widoczny styl :focus-visible", () => {
  const css = fs.readFileSync(path.join(GUI, "styles.css"), "utf8");
  assert.match(css, /:focus-visible/);
});

test("WCAG 1.1.1: canvas ma alternatywę tekstową (lista wykryć)", () => {
  const html = fs.readFileSync(path.join(GUI, "index.html"), "utf8");
  assert.match(html, /id="bbox-canvas"/);
  assert.match(html, /id="detections-list"/);
});

test("WCAG 1.4.3: skrypt scripts/contrast_check.js kończy się kodem 0", () => {
  const script = path.join(ROOT, "scripts", "contrast_check.js");
  const out = execFileSync(process.execPath, [script], { encoding: "utf8" });
  assert.match(out, /Wynik: wszystkie/);
});