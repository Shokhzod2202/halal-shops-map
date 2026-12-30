# Automatic updates — Haydar Business Statistics

This folder lets the site refresh itself with nobody touching it. Everything runs on GitHub Actions (free for public repos).

## What runs, and when

| Workflow | Schedule | What it does |
|---|---|---|
| `.github/workflows/update-site.yml` "Weekly data update" | Mondays 03:17 KST (and by hand: Actions → Run workflow) | Re-crawls halal shops and restaurants from the Muslim Vegukin API (one source per job, politely, ~150 requests/hour max), checks the results, downloads photos for new shops, rebuilds `index.html` and `v2/index.html` from the templates, smoke-tests both pages in a headless phone-sized browser, publishes (commit + tag `site-YYYYMMDD-HHMM`), asks GitHub Pages to deploy, and tests the live site again. If the live site is broken it reverts automatically. |
| `.github/workflows/official-stats.yml` "Monthly official statistics check" | 3rd of each month 09:23 KST | Checks each official publisher (MOJ, MOIS, MOE/KEDI on data.go.kr, KICOX, SGIS on data.go.kr) for a newer release and records it in `snapshots/official_status.json`. The /v2/ stats panel shows each source's data date and flags newer releases. It never changes the layer data. |

## Safety rules (change-proofing)

- **Every source is independent.** A failed crawl for restaurants never blocks shops, and the other way round.
- **Last known good data.** `snapshots/shops.json`, `snapshots/restaurants.json` are only replaced when a new crawl passes every gate (`automation/config.json → gates`):
  - The count may not drop more than 15% from the last good count, or jump more than 3×.
  - At least 90% of the places the app itself reports (`/api/stats`) must be found.
  - Every record needs an id, a name and coordinates inside Korea. At most 5% bad records are allowed, and bad ones are skipped.
  - There may be no duplicate ids, and all JSON must parse.
- **Tolerant API mapping** (`crawl.py → ALIASES`): renamed fields (`lng`/`longitude`, `title`, nested `location` …), extra fields and different response wrappers are accepted.
- **Retries with backoff, 40 s timeouts, 24 s between requests.** On HTTP 429 the crawler waits 10 minutes. There are hard budgets of 700 requests and 300 minutes per crawl.
- **Smoke test before publishing** (`smoke.mjs`, Playwright with the runner's Chrome on a 390×844 phone viewport). It checks that:
  - the map loads and its canvas is present,
  - pins render and the pin count matches the data,
  - the stats totals are right and the "Data updated" note is shown,
  - tapping a pin opens its sheet, restaurants mode works on /v2/,
  - and there are no JavaScript errors.
- **Russian/Uzbek shops** (`snapshots/cis-shops.json`) come from our own research. They are static and never changed or deleted by the automation; edit them by hand only.
- **Basemap fallback** (key-less, free): OpenFreeMap vector → OpenStreetMap raster → CARTO raster. It switches automatically if the style or tiles fail to load.
- **Pinned dependencies**:
  - Actions are pinned by commit SHA, the runner is `ubuntu-24.04`, Python is 3.12 and Node is 22.
  - Playwright 1.66.0 is locked in `package-lock.json` and Pillow 13.0.0 in `requirements.txt`.
  - MapLibre and Supercluster are vendored in `vendor/` and `v2/vendor/`.
  - If setup-python or setup-node ever breaks, the runner's own python3/node are used. If Chrome is missing, Playwright's Chromium is installed.
- **Keepalive.** Every weekly run commits `snapshots/status.json` (heartbeat), and both workflows re-enable each other, so GitHub's 60-day inactivity rule cannot switch the schedules off.
- **Alerts.** On failure, ONE issue per workflow is opened (or commented on) with the label `auto-update`, and GitHub e-mails the repo owner. It is closed automatically on the next good run.

## Switches (`automation/config.json`)

- `pages.main.restaurants`: `true` puts the restaurants button on the main page.
- `pages.main.layers`: `true` builds the main page from the /v2/ template, which has the research layers.
- `pages.v2.*`: the same switches for the preview.
- `pause_publishing`: `true` keeps running and testing but never publishes.

## Rolling back

- Every published version has a git tag `site-YYYYMMDD-HHMM`.
- **To undo the last automatic update:** open the latest "Auto-update data" commit on GitHub and revert it, or run `git revert <sha> && git push`.
- **To go back to a tag:** run `git checkout site-YYYYMMDD-HHMM -- index.html v2/index.html snapshots`, then commit.
- `/v1/` (the old Leaflet page) is never touched by the automation.

## Test switches (Actions → Weekly data update → Run workflow)

- `dry_run`: build and test only.
- `skip_crawl`: rebuild from the snapshots.
- `force_fail=shops,restaurants`: pretend those crawls failed, which proves the old data is kept and an issue is opened.
- `crawl_max_requests`: cap the crawl size.

## Research layers (/v2/data) — sources and how to refresh

The layer files are fixed snapshots built on our own machine from official downloads. Building them needs polygon matching (shapely, mapshaper) and some manual review, so they are **not** rebuilt automatically. The monthly watcher reports when a newer release exists.

| Layer | Source | Snapshot date | Fetch method |
|---|---|---|---|
| Nationality by district | MOJ monthly statistics "지역별 외국인(등록+거소) 현황" (immigration.go.kr board 227) | 2026-09-30 | xlsx attachment on the board post, anonymous |
| Neighbourhood density | MOIS "지방자치단체 외국인주민 현황" (mois.go.kr board BBSMSTR_000000000014) + MOJ "등록외국인 지역별 현황" (file 2.5) | 2025-11-01 / 2026-09-30 | xlsx attachments, anonymous |
| Universities (finder, v2/data/univ2.json) | MOE/KEDI "국내 고등교육기관 내 외국인 유학생 현황" (moe.go.kr board 350; campus x nationality x programme) | 2026-04-01 | xlsx attachment, anonymous; parsed by factors/fetch_univ_nationality.py, packed by factors/build_v2_natuniv.py |
| Nationality multi-select (v2/data/nat.json) | same MOJ district table as above, all ~205 nationalities | 2026-09-30 | packed by factors/build_v2_natuniv.py |
| Store gaps (v2/data/gap.json, gap_area.json) | MOIS dong totals + WorldPop 2025 100 m grid + OSM (Geofabrik) | 2025-11-01 / 2025 / 2026-12-12 | factors/build_gaps_precise.py (see factors/README.md section 9) |
| Industrial zones | KICOX 전국산업단지 현황통계 (kicox.or.kr boardList/1110) | 2026 Q2 | xlsx attachment, anonymous |
| Boundaries / population | SGIS via data.go.kr 15129688 | 2025-06-30 | zip download, anonymous |

**Store gaps** (`v2/data/gap.json`, `v2/data/gap_area.json`) are also fixed snapshots. They were computed on our own machine against the 14 Dec 2026 shop list, using the WorldPop 100 m grid, OSM and SGIS polygons (see factors/README section 9 on the build machine). The weekly run refreshes the shop pins but does not recompute the gaps; those raw inputs are hundreds of MB and are not in this repo.

Every build checks that each file listed in `config.json -> layer_data_files` exists and parses, and the smoke test checks that /v2/ can load them. The automation never writes `v2/data/`. When other v2 features change `v2/index.html` by hand, apply the same change to `automation/templates/v2.html`, or the next weekly rebuild will undo it.

No API keys are needed for anything that currently runs.

## Area statistics (/v2/stats/)

A plain page that ranks the 256 districts (or the provinces) by people, shops and room for a shop. It reads `snapshots/*.json` and `v2/data/*.json` when it opens, so the weekly update refreshes it and nothing has to be rebuilt. Test: `node --test v2/stats/*.test.mjs`. The /v2/ map links to it at the end of Map layers.
