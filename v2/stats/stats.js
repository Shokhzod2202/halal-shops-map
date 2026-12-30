// Area statistics: joins the shops (refreshed every week) to the 256 districts and ranks them.
// Pure functions first, so `node --test v2/stats/` can check them without a browser.

export const GROUPS = {
  mus: "Muslim-majority countries",
  cis: "Uzbekistan, Russia and CIS",
  t: "All foreigners",
};
export const SORTS = {
  room: "Room for a shop",
  people: "Most people",
  shops: "Most shops",
};
const PROVINCES = {
  "서울특별시": "Seoul", "부산광역시": "Busan", "대구광역시": "Daegu", "인천광역시": "Incheon",
  "광주광역시": "Gwangju", "대전광역시": "Daejeon", "울산광역시": "Ulsan", "세종특별자치시": "Sejong",
  "경기도": "Gyeonggi", "강원특별자치도": "Gangwon", "충청북도": "Chungbuk", "충청남도": "Chungnam",
  "전북특별자치도": "Jeonbuk", "전라남도": "Jeonnam", "경상북도": "Gyeongbuk", "경상남도": "Gyeongnam",
  "제주특별자치도": "Jeju",
  "전남광주통합특별시": "Jeonnam-Gwangju",
};
export const province = (p) => PROVINCES[p.sdf] || p.sdf || p.sd;

const inRing = (x, y, ring) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};
const polygons = (g) => (g.type === "Polygon" ? [g.coordinates] : g.coordinates);
export const contains = (g, x, y) =>
  polygons(g).some((rings) => inRing(x, y, rings[0]) && !rings.slice(1).some((h) => inRing(x, y, h)));

/** The district a place stands in. The outlines are simplified, so on a coast take the nearest edge. */
export function districtOf(features, lng, lat) {
  const hit = features.find((f) => contains(f.geometry, lng, lat));
  if (hit) return hit;
  let best = null, least = Infinity;
  const k = Math.cos((lat * Math.PI) / 180);
  for (const f of features)
    for (const rings of polygons(f.geometry))
      for (const [x, y] of rings[0]) {
        const d = ((x - lng) * k) ** 2 + (y - lat) ** 2;
        if (d < least) { least = d; best = f; }
      }
  return best;
}

/** One row per district: who lives there and what is open there. */
export function rowsOf(features, { shops, cis, restaurants }) {
  const rows = new Map(features.map((f) => [f.properties.id, {
    id: f.properties.id, name: f.properties.n, province: province(f.properties),
    t: +f.properties.t || 0, mus: +f.properties.mus || 0, cis: +f.properties.cis || 0,
    halal: 0, russian: 0, food: 0,
  }]));
  const add = (list, key) => {
    for (const r of list) {
      const lat = +r.lat, lng = +(r.lon ?? r.lng);
      if (!lat || !lng) continue;
      rows.get(districtOf(features, lng, lat).properties.id)[key]++;
    }
  };
  add(shops, "halal");
  add(cis.filter((r) => !r.duplicate_of), "russian");
  add(restaurants, "food");
  return [...rows.values()].map((r) => ({ ...r, shops: r.halal + r.russian }));
}

/** People for each shop if one more opened. It works where there is no shop yet, too. */
export const room = (r, group) => r[group] / (r.shops + 1);

export function byProvince(rows) {
  const m = new Map();
  for (const r of rows) {
    const p = m.get(r.province) || { id: r.province, name: r.province, province: "", t: 0, mus: 0, cis: 0, halal: 0, russian: 0, food: 0, shops: 0 };
    for (const k of ["t", "mus", "cis", "halal", "russian", "food", "shops"]) p[k] += r[k];
    m.set(r.province, p);
  }
  return [...m.values()];
}

export function ranked(rows, { group, sort, query = "" }) {
  const q = query.trim().toLowerCase();
  const value = sort === "room" ? (r) => room(r, group) : sort === "people" ? (r) => r[group] : (r) => r.shops;
  return rows
    .filter((r) => !q || `${r.name} ${r.province}`.toLowerCase().includes(q))
    .map((r) => ({ ...r, value: value(r) }))
    .sort((a, b) => b.value - a.value || b[group] - a[group] || (a.name < b.name ? -1 : 1));
}

/** Places that came or went at the last weekly check, by name when the list still has it. */
export function changes(status, lists) {
  const out = { added: [], removed: 0 };
  for (const [key, list] of Object.entries(lists)) {
    const s = status.sources?.[key];
    if (!s) continue;
    for (const id of s.added || []) out.added.push(list.find((r) => String(r.id) === String(id))?.name || `#${id}`);
    out.removed += (s.removed || []).length;
  }
  return out;
}

// ---- the page ----
if (typeof document !== "undefined") start();

async function start() {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const n = (x) => Math.round(x).toLocaleString("en-US");
  const load = async (path) => {
    const r = await fetch(path);
    if (!r.ok) throw new Error(`${path}: ${r.status}`);
    return r.json();
  };
  let rows;
  try {
    const [district, gap, shops, cis, restaurants, status] = await Promise.all([
      load("../data/district.json"), load("../data/gap.json"), load("../../snapshots/shops.json"),
      load("../../snapshots/cis-shops.json"), load("../../snapshots/restaurants.json"), load("../../snapshots/status.json"),
    ]);
    rows = rowsOf(district.features, { shops: shops.records, cis: cis.records, restaurants: restaurants.records });
    const sum = (k) => rows.reduce((a, r) => a + r[k], 0);
    const none = rows.filter((r) => !r.shops && r.mus >= 1000).length;
    $("tiles").innerHTML = [
      [sum("halal"), "halal shops"], [sum("russian"), "Russian/Uzbek shops"],
      [sum("food"), "halal restaurants"], [none, "districts with 1,000+ people from Muslim-majority countries and no shop"],
    ].map(([v, l]) => `<div><b>${n(v)}</b><span>${l}</span></div>`).join("");
    const c = changes(status, { shops: shops.records, restaurants: restaurants.records });
    const day = new Date(status.site_data_updated).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Seoul" });
    $("fresh").textContent = `Shops checked ${day}. ` + (c.added.length || c.removed
      ? `New since the check before: ${c.added.length ? c.added.join(", ") : "none"}. Gone: ${c.removed}.`
      : "Nothing new or gone since the check before.");
    $("gaps").innerHTML = gap.features.map((f) => f.properties).filter((p) => p.pri).sort((a, b) => a.rk - b.rk).slice(0, 10)
      .map((p) => `<li><div><b>${esc(p.n)}</b><small>${esc([p.ple, p.g, PROVINCES[p.sd] || p.sd].filter(Boolean).join(", "))}</small></div><div class="v"><b>${n(p.ke)}</b><small>people, about</small></div><div class="v"><b>${p.nk.toFixed(1)} km</b><small>to a shop</small></div></li>`).join("");
    $("gapnote").textContent = `Worked out on ${gap.meta.generated} for ${gap.meta.n_shops} shops. A shop opened since then is not counted here.`;
  } catch (e) {
    $("list").innerHTML = '<p class="empty">The statistics did not load. Check the connection and <button id="again" type="button">try again</button></p>';
    $("again").onclick = () => location.reload();
    console.warn(e);
    return;
  }
  const state = { level: "district", group: "mus", sort: "room", query: "", all: false };
  const seg = (id, options) => {
    $(id).innerHTML = Object.entries(options).map(([k, l]) => `<button type="button" data-v="${k}" aria-pressed="${state[id] === k}">${l}</button>`).join("");
    $(id).onclick = (e) => {
      const v = e.target.closest("button")?.dataset.v;
      if (!v) return;
      state[id] = v; state.all = false;
      for (const b of $(id).children) b.setAttribute("aria-pressed", b.dataset.v === v);
      draw();
    };
  };
  const draw = () => {
    const found = ranked(state.level === "province" ? byProvince(rows) : rows, state);
    const max = Math.max(1, ...found.map((r) => r.value));
    const shown = state.all ? found : found.slice(0, 25);
    $("what").textContent = {
      room: "People for each shop if one more opened. The longer the bar, the fewer shops for the people there.",
      people: "People living there.",
      shops: "Halal and Russian/Uzbek shops there.",
    }[state.sort];
    $("list").innerHTML = shown.length
      ? `<table><thead><tr><th>Area</th><th>People</th><th>Shops</th><th>${state.sort === "room" ? "Per shop, with one more" : "Restaurants"}</th></tr></thead><tbody>` +
        shown.map((r) => `<tr title="${esc(r.name)}: ${r.halal} halal, ${r.russian} Russian/Uzbek, ${r.food} restaurants"><td><b>${esc(r.name)}</b><small>${esc(r.province)}</small><i class="bar"><i style="width:${(100 * r.value) / max}%"></i></i></td><td>${n(r[state.group])}</td><td>${r.shops || "none"}</td><td>${state.sort === "room" ? n(r.value) : r.food}</td></tr>`).join("") + "</tbody></table>"
      : '<p class="empty">No area has that name. Try the Korean name, or a province such as Gyeonggi.</p>';
    $("more").hidden = state.all || found.length <= 25;
    $("more").textContent = `Show all ${found.length}`;
  };
  seg("level", { district: "Districts", province: "Provinces" });
  seg("group", GROUPS);
  seg("sort", SORTS);
  $("q").oninput = (e) => { state.query = e.target.value; draw(); };
  $("more").onclick = () => { state.all = true; draw(); };
  draw();
}
