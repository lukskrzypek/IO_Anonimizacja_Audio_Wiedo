#!/usr/bin/env node
"use strict";

const fs = require("node:fs");
const path = require("node:path");

const CSS_PATH = path.join(__dirname, "..", "src", "gui", "styles.css");

function parseCssVars(css) {
  const vars = {};
  const rootMatch = css.match(/:root\s*\{([^}]*)\}/s);
  const source = rootMatch ? rootMatch[1] : css;
  const re = /(--[a-z0-9-]+)\s*:\s*([^;]+);/gi;
  let m;
  while ((m = re.exec(source)) !== null) {
    vars[m[1].trim()] = m[2].trim();
  }
  return vars;
}

function hexToRgb(hex) {
  const clean = hex.replace("#", "").trim();
  if (clean.length === 3) {
    return [
      parseInt(clean[0] + clean[0], 16),
      parseInt(clean[1] + clean[1], 16),
      parseInt(clean[2] + clean[2], 16),
    ];
  }
  if (clean.length === 6) {
    return [
      parseInt(clean.slice(0, 2), 16),
      parseInt(clean.slice(2, 4), 16),
      parseInt(clean.slice(4, 6), 16),
    ];
  }
  throw new Error(`Nieobsługiwany format koloru HEX: ${hex}`);
}

function resolveColor(value, vars) {
  let v = value.trim();
  if (v.startsWith("var(")) {
    const name = v.slice(4, -1).split(",")[0].trim();
    v = vars[name];
    if (!v) throw new Error(`Brak zmiennej CSS: ${name}`);
  }
  if (v.startsWith("#")) return hexToRgb(v);
  const rgbMatch = v.match(/rgba?\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
  if (rgbMatch) return [Number(rgbMatch[1]), Number(rgbMatch[2]), Number(rgbMatch[3])];
  throw new Error(`Nieobsługiwany format koloru: ${v}`);
}

function relativeLuminance([r, g, b]) {
  const srgb = [r, g, b].map((c) => {
    const n = c / 255;
    return n <= 0.03928 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * srgb[0] + 0.7152 * srgb[1] + 0.0722 * srgb[2];
}

function contrastRatio(rgb1, rgb2) {
  const l1 = relativeLuminance(rgb1);
  const l2 = relativeLuminance(rgb2);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

// Pary do sprawdzenia. Jeśli zmienna nie istnieje w styles.css, używany jest kolor fallback z CSS.
const PAIRS = [
  { name: "Tekst główny na tle strony", fg: "--text", bg: "--bg", min: 4.5, fallbackFg: "#111827", fallbackBg: "#f9fafb" },
  { name: "Tekst główny na karcie/panelu", fg: "--text", bg: "--surface", min: 4.5, fallbackFg: "#111827", fallbackBg: "#ffffff" },
  { name: "Tekst pomocniczy (muted) na panelu", fg: "--muted", bg: "--surface", min: 4.5, fallbackFg: "#4b5563", fallbackBg: "#ffffff" },
  { name: "Przycisk główny (tekst na --primary)", fg: "--on-primary", bg: "--primary", min: 4.5, fallbackFg: "#ffffff", fallbackBg: "#0b57d0" },
  { name: "Przycisk niebezpieczny (tekst na --danger)", fg: "--on-danger", bg: "--danger", min: 4.5, fallbackFg: "#ffffff", fallbackBg: "#b91c1c" },
  { name: "Tekst błędu na panelu", fg: "--danger", bg: "--surface", min: 4.5, fallbackFg: "#b91c1c", fallbackBg: "#ffffff" },
  { name: "Ramka fokusu (:focus-visible) na tle strony", fg: "--focus", bg: "--bg", min: 3.0, fallbackFg: "#0b57d0", fallbackBg: "#f9fafb" },
  { name: "Ramka fokusu (:focus-visible) na panelu", fg: "--focus", bg: "--surface", min: 3.0, fallbackFg: "#0b57d0", fallbackBg: "#ffffff" },
];

function main() {
  if (!fs.existsSync(CSS_PATH)) {
    console.error(`Nie znaleziono pliku: ${CSS_PATH}`);
    process.exit(1);
  }
  const css = fs.readFileSync(CSS_PATH, "utf8");
  const vars = parseCssVars(css);
  const foundVars = Object.keys(vars).length;

  console.log(`Analiza kontrastu: ${path.relative(process.cwd(), CSS_PATH)} (zmienne CSS: ${foundVars})`);
  console.log("--------------------------------------------------------------------------------");

  let failed = 0;
  for (const pair of PAIRS) {
    const fgRaw = vars[pair.fg] || pair.fallbackFg;
    const bgRaw = vars[pair.bg] || pair.fallbackBg;
    const fgSource = vars[pair.fg] ? pair.fg : `${pair.fallbackFg} (fallback)`;
    const bgSource = vars[pair.bg] ? pair.bg : `${pair.fallbackBg} (fallback)`;

    const ratio = contrastRatio(resolveColor(fgRaw, vars), resolveColor(bgRaw, vars));
    const ok = ratio >= pair.min;
    if (!ok) failed += 1;

    const status = ok ? "PASS" : "FAIL";
    console.log(
      `[${status}] ${pair.name}: ${ratio.toFixed(2)}:1 (min ${pair.min.toFixed(1)}:1) | ${fgSource} vs ${bgSource}`
    );
  }

  console.log("--------------------------------------------------------------------------------");
  if (failed > 0) {
    console.error(`Wynik: ${failed} par(y) poniżej progu WCAG 2.1 AA.`);
    process.exit(1);
  }
  console.log(`Wynik: wszystkie ${PAIRS.length} par(y) spełniają próg WCAG 2.1 AA.`);
  process.exit(0);
}

main();