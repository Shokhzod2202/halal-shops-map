// Headless-browser smoke test of the built (or live) site on a phone-sized viewport.
// Usage: node smoke.mjs <baseUrl> <screenshotDir>      (expected counts are read from each page's own DATA)
// Exit 0 = all checks passed, 1 = a check failed.
import { chromium } from "playwright";
import fs from "node:fs";
const base = (process.argv[2] || "http://127.0.0.1:8765/").replace(/\/?$/, "/");
const outDir = process.argv[3] || "smoke-shots";
fs.mkdirSync(outDir, { recursive: true });
const pages = [["main", base], ["v2", base + "v2/"]];
const IGNORE = /Failed to load resource|net::|ERR_|AJAXError|tile|\.pbf|\.png|\.webp|\.jpg|status of 4\d\d|status of 5\d\d|favicon|CORS|Access-Control|ERR_NAME_NOT_RESOLVED|Fetch API|NetworkError|Failed to fetch/i;

async function launch() {
  const tries = [{ channel: "chrome" }, {}, process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : null].filter(Boolean);
  let last;
  for (const o of tries) { try { return await chromium.launch({ ...o, headless: true }); } catch (e) { last = e; } }
  throw last;
}
const results = []; let failed = false;
const browser = await launch();
for (const [name, url] of pages) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1 HaydarSmokeTest" });
  const p = await ctx.newPage(); const errs = [];
  p.on("pageerror", e => errs.push("pageerror: " + String(e && e.message || e).slice(0, 300)));
  p.on("console", m => { if (m.type() === "error" && !IGNORE.test(m.text())) errs.push("console: " + m.text().slice(0, 300)); });
  const r = { page: name, url, checks: {}, errors: errs };
  const check = (k, ok, info) => { r.checks[k] = { ok: !!ok, info }; if (!ok) failed = true; };
  try {
    const resp = await p.goto(url + "?smoke=" + Date.now(), { waitUntil: "domcontentloaded", timeout: 60000 });
    check("http", resp && resp.status() < 400, resp && resp.status());
    await p.waitForFunction(() => window.__map && window.DATA, null, { timeout: 30000 });
    const exp = await p.evaluate(() => ({ shops: DATA.shops.length, cis: DATA.cis.length, restaurants: (DATA.restaurants || []).length, meta: typeof META !== "undefined" ? META : null }));
    r.expected = exp;
    if (process.env.EXPECT_UPDATED_ISO) check("expected_version_live", exp.meta && exp.meta.updated_iso === process.env.EXPECT_UPDATED_ISO, exp.meta && exp.meta.updated_iso);
    check("data_present", exp.shops > 0 && exp.cis > 0, exp.shops + "+" + exp.cis);
    let styleOk = false;
    try { await p.waitForFunction(() => window.__map.isStyleLoaded(), null, { timeout: 30000 }); styleOk = true; } catch (_) {}
    check("map_style_loaded", styleOk, await p.evaluate(() => "fallback=" + (window.__fallback || 0)));
    await p.waitForTimeout(3500);
    const st = await p.evaluate(() => ({ cnt: (document.getElementById("cnt") || {}).textContent || "", markers: document.querySelectorAll(".mk").length, canvas: !!document.querySelector("canvas.maplibregl-canvas") }));
    r.state = st;
    check("canvas", st.canvas);
    check("markers_rendered", st.markers > 0, st.markers);
    check("pin_count_shown", st.cnt.includes(String(exp.shops + exp.cis)), st.cnt);
    await p.screenshot({ path: outDir + "/" + name + "-1-map.png" });
    // stats panel: totals + data-updated note
    await p.click("#statsBtn"); await p.waitForTimeout(800);
    const stats = await p.evaluate(() => ({ tot: (document.querySelector("#stats .kpi.tot b") || {}).textContent, upd: (document.querySelector("#stats .dupd") || {}).textContent || "", srcs: document.querySelectorAll("#stats .srcs div").length }));
    check("stats_total", Number(stats.tot) === exp.shops + exp.cis, stats.tot);
    check("data_updated_note", /Data updated/.test(stats.upd), stats.upd + " / sources=" + stats.srcs);
    await p.screenshot({ path: outDir + "/" + name + "-2-stats.png" });
    await p.click("#closeStats"); await p.waitForTimeout(500);
    // zoom to Ansan and tap a pin -> sheet opens
    await p.evaluate(() => window.__map.jumpTo({ center: [126.795, 37.33], zoom: 14.5 })); await p.waitForTimeout(3000);
    let sheet = "";
    const ids = await p.evaluate(() => [...document.querySelectorAll(".pinw")].map(e => e.dataset.id));
    for (const id of ids) {
      const el = await p.$('.pinw[data-id="' + id + '"] .dot'); const bx = el && await el.boundingBox();
      if (!bx || bx.y < 230 || bx.y > 700) continue;
      await p.touchscreen.tap(bx.x + bx.width / 2, bx.y + bx.height / 2); await p.waitForTimeout(1200);
      sheet = await p.evaluate(() => document.getElementById("sheet").classList.contains("open") ? document.getElementById("sc").innerText.slice(0, 80).replace(/\n/g, " | ") : "");
      if (sheet) break;
    }
    check("pin_tap_opens_sheet", !!sheet, sheet);
    await p.screenshot({ path: outDir + "/" + name + "-3-sheet.png" });
    await p.evaluate(() => document.getElementById("cl").click()); await p.waitForTimeout(400);
    if (exp.restaurants > 0) {
      // New design (2026-12-17): on phones the search/filter panel is collapsed behind the header's filter button.
      const flt = await p.$("#fltBtn");
      if (flt && !(await p.$eval("#bRest", el => { const r = el.getBoundingClientRect(); if (!r.width || !r.height) return false; const cs = getComputedStyle(el.closest("#filters") || el); return cs.visibility !== "hidden" && cs.display !== "none" && Number(cs.opacity) > 0.1; })) && await flt.isVisible()) {
        await flt.click(); await p.waitForTimeout(500);
        check("filters_open_for_restaurants", await p.$eval("#bRest", el => { const r = el.getBoundingClientRect(); if (!r.width || !r.height) return false; const cs = getComputedStyle(el.closest("#filters") || el); return cs.visibility !== "hidden" && cs.display !== "none" && Number(cs.opacity) > 0.1; }));
      }
      await p.click("#bRest"); await p.waitForTimeout(1500);
      const c = await p.evaluate(() => document.getElementById("cnt").textContent);
      check("restaurants_mode", c.includes(String(exp.restaurants)), c);
      await p.click("#bAll"); await p.waitForTimeout(800);
      if (flt && await p.evaluate(() => document.body.classList.contains("filters-open")) && await flt.isVisible()) { await flt.click(); await p.waitForTimeout(400); }
    }
    if (await p.$("#layersBtn")) {   // research layers (v2 preview, and the main page since the 2026-12-14 promotion)
      const files = ["dong","district","gap","gap_area","univ","univ2","nat","zones"];
      const st2 = await p.evaluate(async ([fs, pre, base]) => { const o = {}; for (const f of fs) { try { const r = await fetch(new URL(pre + f + ".json", base), {cache:"no-store"}); const j = await r.json(); o[f] = r.status === 200 && !!j; } catch (e) { o[f] = false; } } return o; }, [files, name === "v2" ? "data/" : "v2/data/", url]);
      check("layer_data_loads", Object.values(st2).every(Boolean), st2);
      const tg = {};
      for (const k of ["dong","dist","dongn","univ","zone","gap","cover","shops"]) {
        await p.evaluate((k) => { const el = document.getElementById("tg-" + k); if (el) { el.checked = !el.checked; el.dispatchEvent(new Event("change")); } }, k); await p.waitForTimeout(2500);
        tg[k] = await p.evaluate((k) => { const el = document.getElementById("tg-" + k); return el ? el.checked : null; }, k);
        await p.evaluate((k) => { const el = document.getElementById("tg-" + k); if (el) { el.checked = !el.checked; el.dispatchEvent(new Event("change")); } }, k); await p.waitForTimeout(800);
      }
      check("layer_toggles", Object.values(tg).every(v => v !== null), tg);
    }
    check("no_js_errors", errs.length === 0, errs.slice(0, 5));
  } catch (e) {
    check("exception", false, String(e && e.message || e).slice(0, 300));
    try { await p.screenshot({ path: outDir + "/" + name + "-error.png" }); } catch (_) {}
  }
  results.push(r); await ctx.close();
}
await browser.close();
fs.writeFileSync(outDir + "/smoke-result.json", JSON.stringify(results, null, 1));
for (const r of results) for (const [k, v] of Object.entries(r.checks)) console.log((v.ok ? "PASS " : "FAIL ") + r.page + " " + k + (v.info !== undefined ? " :: " + JSON.stringify(v.info) : ""));
console.log(failed ? "SMOKE TEST FAILED" : "SMOKE TEST PASSED");
process.exit(failed ? 1 : 0);
