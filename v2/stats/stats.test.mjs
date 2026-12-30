import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { byProvince, changes, contains, districtOf, ranked, room, rowsOf } from "./stats.js";

const read = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url)));
const square = (id, x, more) => ({
  properties: { id, n: id, sdf: "경기도", t: 100, mus: 50, cis: 10, ...more },
  geometry: { type: "Polygon", coordinates: [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]] },
});

test("a place counts where it stands, or in the nearest district when it is off the coast", () => {
  const f = [square("a", 0), square("b", 1)];
  assert.equal(contains(f[0].geometry, 0.5, 0.5), true);
  assert.equal(districtOf(f, 1.5, 0.5).properties.id, "b");
  assert.equal(districtOf(f, 2.2, 0.9).properties.id, "b");
});

test("a shop on both lists counts once, and an area with no shop can still be ranked", () => {
  const f = [square("a", 0), square("b", 1, { mus: 40 })];
  const rows = rowsOf(f, {
    shops: [{ lat: 0.5, lon: 0.5 }],
    cis: [{ lat: 0.5, lng: 0.4 }, { lat: 0.5, lng: 0.5, duplicate_of: "1" }],
    restaurants: [{ lat: 0.5, lon: 1.5 }],
  });
  assert.deepEqual(rows.map((r) => [r.halal, r.russian, r.food, r.shops]), [[1, 1, 0, 2], [0, 0, 1, 0]]);
  assert.equal(room(rows[1], "mus"), 40);
  assert.deepEqual(ranked(rows, { group: "mus", sort: "room" }).map((r) => r.id), ["b", "a"]);
  assert.deepEqual(ranked(rows, { group: "mus", sort: "people" }).map((r) => r.id), ["a", "b"]);
  assert.deepEqual(ranked(rows, { group: "mus", sort: "room", query: "GYEONG" }).length, 2);
  assert.equal(byProvince(rows)[0].mus, 90);
});

test("the last check's new and gone places", () => {
  const c = changes({ sources: { shops: { added: ["7", "8"], removed: ["1"] } } }, { shops: [{ id: "7", name: "New Mart" }] });
  assert.deepEqual(c, { added: ["New Mart", "#8"], removed: 1 });
});

test("with the real files no place is lost and every province has its English name", () => {
  const lists = {
    shops: read("../../snapshots/shops.json").records,
    cis: read("../../snapshots/cis-shops.json").records,
    restaurants: read("../../snapshots/restaurants.json").records,
  };
  const rows = rowsOf(read("../data/district.json").features, lists);
  const sum = (k) => rows.reduce((a, r) => a + r[k], 0);
  assert.equal(sum("halal"), lists.shops.length);
  assert.equal(sum("food"), lists.restaurants.length);
  assert.equal(sum("russian"), lists.cis.filter((r) => !r.duplicate_of).length);
  assert.ok(byProvince(rows).every((p) => /^[A-Z][a-z]+(-[A-Z][a-z]+)?$/.test(p.name)), byProvince(rows).map((p) => p.name).join());
});
