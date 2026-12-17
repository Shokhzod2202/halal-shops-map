#!/usr/bin/env python3
"""Rebuild the site data and pages from versioned templates + last-known-good snapshots.

Usage: build_site.py [--candidates DIR] [--no-photos] [--force-fail SOURCE]

* Each source (shops, restaurants) is handled independently: a crawl result in --candidates
  is accepted only if it passes every sanity gate; otherwise the last good snapshot is kept.
* The Russian/Uzbek (CIS) shops are a static, hand-researched dataset (snapshots/cis-shops.json),
  never modified automatically.
* Writes: index.html, v2/index.html, snapshots/*.json, snapshots/status.json, img/{t,l}/<id>.webp (new photos).
* Exit code 0 = built (check snapshots/status.json for per-source failures), 2 = template/build error.
"""
import json, os, sys, re, time, datetime, argparse, io, urllib.request, shutil
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
CFG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
SNAP = os.path.join(ROOT, "snapshots")
KST = datetime.timezone(datetime.timedelta(hours=9))
def now_kst(): return datetime.datetime.now(KST)
def jload(p, default=None):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return default
def jdump(obj, p, compact=False):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact: json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else: json.dump(obj, f, ensure_ascii=False, indent=1)
    json.load(open(tmp, encoding="utf-8"))   # validate before replacing
    os.replace(tmp, p)

PROV = [("서울","Seoul"),("경기","Gyeonggi"),("인천","Incheon"),("강원","Gangwon"),("충청북도","Chungcheongbuk-do"),("충북","Chungcheongbuk-do"),
 ("충청남도","Chungcheongnam-do"),("충남","Chungcheongnam-do"),("대전","Daejeon"),("세종","Sejong"),("전북","Jeonbuk"),("전라북도","Jeonbuk"),
 ("전라남도","Jeollanam-do"),("전남","Jeollanam-do"),("광주","Gwangju"),("경상북도","Gyeongsangbuk-do"),("경북","Gyeongsangbuk-do"),
 ("경상남도","Gyeongsangnam-do"),("경남","Gyeongsangnam-do"),("대구","Daegu"),("울산","Ulsan"),("부산","Busan"),("제주","Jeju")]
ORDER = ["Seoul","Gyeonggi","Incheon","Gangwon","Chungcheongbuk-do","Chungcheongnam-do","Daejeon","Sejong","Jeonbuk","Jeollanam-do","Gwangju","Gyeongsangbuk-do","Daegu","Gyeongsangnam-do","Ulsan","Busan","Jeju","Unknown"]
def province(addr):
    a = (addr or "").strip()
    for k, v in PROV:
        if a.startswith(k): return v
    if a.startswith("경산"): return "Gyeongsangbuk-do"
    return "Unknown"
def clean_phone(p):
    if not p or "kiritilmagan" in str(p): return ""
    return str(p).strip()
def s(v): return "" if v is None else str(v)

def to_record(p, kind):
    """Crawl place (canonical field names) -> snapshot record (same shape as the original shops.json)."""
    lat, lon = p.get("lat"), p.get("lon"); addr = s(p.get("address"))
    base = CFG["api"]["photo_base"].rstrip("/") + "/"
    return {
      "id": s(p["id"]), "name": s(p.get("name")), "address": addr, "province": province(addr),
      "city_as_listed": s(p.get("city")), "phone": clean_phone(p.get("phone")),
      "telegram": s(p.get("telegramUrl")), "instagram": s(p.get("instagramUrl")), "tiktok": s(p.get("tiktokUrl")),
      "menu_url": s(p.get("menuUrl")), "naver_map": s(p.get("naverMapUrl")), "kakao_map": s(p.get("kakaoMapUrl")),
      "google_maps": "https://www.google.com/maps/search/?api=1&query=%s,%s" % (lat, lon),
      "lat": lat, "lon": lon, "hours_or_note": s(p.get("ownerNote")),
      "rating": p.get("averageRating"), "review_count": p.get("reviewCount"),
      "category": CFG["sources"][kind]["category"],
      "photo_url": (base + str(p["photo"]).lstrip("/")) if p.get("photo") and not str(p["photo"]).startswith("http") else s(p.get("photo")),
      "source_record": CFG["api"]["base"].rstrip("/") + "/api/place/" + s(p["id"]),
    }
def sort_records(rows):
    rows.sort(key=lambda r: (ORDER.index(r["province"]) if r["province"] in ORDER else 99, r["city_as_listed"].lower(), r["name"].lower()))
    return rows

def gate(kind, cand, last):
    """Return (ok, reason, records). Never lets a failed / partial / garbled crawl replace good data."""
    G = CFG["gates"]; bb = G["korea_bbox"]
    if not cand: return False, "no crawl result (job did not run or crashed)", None
    if cand.get("status") != "ok": return False, "crawl failed: " + s(cand.get("error"))[:300], None
    places = cand.get("places") or []
    if not isinstance(places, list) or not places: return False, "crawl returned no places", None
    recs, bad = [], 0
    for p in places:
        try:
            if not s(p.get("id")) or not s(p.get("name")).strip(): bad += 1; continue
            lat, lon = float(p["lat"]), float(p["lon"])
            if not (bb["lat_min"] <= lat <= bb["lat_max"] and bb["lon_min"] <= lon <= bb["lon_max"]): bad += 1; continue
            recs.append(to_record(dict(p, lat=lat, lon=lon), kind))
        except Exception: bad += 1
    ids = [r["id"] for r in recs]
    if len(set(ids)) != len(ids): return False, "duplicate ids in crawl", None
    total = len(recs) + bad + int(cand.get("dropped_unusable_records") or 0)
    if total and bad / total > G["max_bad_record_fraction"]:
        return False, "too many invalid records (%d of %d: missing name/coords or outside Korea)" % (bad, total), None
    n_last = len((last or {}).get("records") or [])
    if n_last and len(recs) < n_last * (1 - G["max_drop_fraction"]):
        return False, "count dropped from %d to %d (more than %d%%)" % (n_last, len(recs), G["max_drop_fraction"] * 100), None
    if n_last and len(recs) > n_last * G["max_growth_factor"]:
        return False, "count jumped from %d to %d (suspicious)" % (n_last, len(recs)), None
    app_total = ((cand.get("stats") or {}).get("app_stated_total"))
    if isinstance(app_total, int) and app_total > 0 and len(recs) < app_total * G["min_fraction_of_app_total"]:
        return False, "only %d of the %d places the app reports were found (crawl incomplete)" % (len(recs), app_total), None
    return True, "ok (%d places, %d invalid skipped)" % (len(recs), bad), sort_records(recs)

# ---------- photos ----------
def ensure_photo(rec, budget):
    t = os.path.join(ROOT, "img", "t", rec["id"] + ".webp"); l = os.path.join(ROOT, "img", "l", rec["id"] + ".webp")
    if os.path.exists(t) and os.path.exists(l): return "have"
    if not rec.get("photo_url") or budget[0] <= 0: return "skip"
    try:
        from PIL import Image, ImageOps
    except Exception: return "no-pillow"
    budget[0] -= 1
    try:
        time.sleep(float(CFG["api"]["interval_seconds"]))
        req = urllib.request.Request(rec["photo_url"], headers={"User-Agent": CFG["api"]["user_agent"]})
        data = urllib.request.urlopen(req, timeout=40).read(15_000_000)
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        if im.width < 64 or im.height < 64: return "too-small"
        large = im.copy(); large.thumbnail((800, 800))
        thumb = ImageOps.fit(im, (128, 128))
        os.makedirs(os.path.dirname(t), exist_ok=True); os.makedirs(os.path.dirname(l), exist_ok=True)
        large.save(l + ".tmp", "WEBP", quality=80); thumb.save(t + ".tmp", "WEBP", quality=80)
        os.replace(l + ".tmp", l); os.replace(t + ".tmp", t)
        return "new"
    except Exception as e:
        print("photo failed", rec["id"], type(e).__name__, str(e)[:120]); return "failed"

# ---------- page data ----------
MAP_KEYS = ['id','name','address','province','phone','telegram','instagram','tiktok','menu_url','naver_map','lat','lon','hours_or_note','rating','review_count','category']
def map_rows(snap, kind):
    out = []
    for r in (snap or {}).get("records") or []:
        if r.get("lat") is None or r.get("lon") is None: continue
        d = {k: r.get(k) for k in MAP_KEYS}
        d["ph"] = 1 if CFG["sources"][kind]["photos"] and os.path.exists(os.path.join(ROOT, "img", "t", "%s.webp" % r["id"])) else 0
        out.append(d)
    return out
def cis_rows():
    out = []
    for r in jload(os.path.join(SNAP, "cis-shops.json"))["records"]:
        if r.get('duplicate_of'): continue
        out.append({'id':'c%d'%r['no'],'t':'cis','no':r['no'],'name':r['name'],'chain':r['chain'],'address':r['address'],'province':r['province'],'phone':r['phone'],
          'lat':float(r['lat']),'lon':float(r['lng']),'hours':r['hours'],'biz':r['biz_type'],'desc':r['description'],'unv':r['unverified_note'],
          'apx':1 if r['location_precision']=='approximate' else 0,'src':r['source_url'],'kk':r['kakao_place_url'],'category':'Russian/Uzbek shop'})
    return out
def js(obj): return json.dumps(obj, ensure_ascii=False).replace('</', '<\\/')
def fmt_date(iso):
    if isinstance(iso, str) and len(iso) == 10:
        try: return datetime.date.fromisoformat(iso).strftime("%-d %b %Y")
        except Exception: return iso
    try: return datetime.datetime.fromisoformat(iso).astimezone(KST).strftime("%-d %b %Y")
    except Exception: return iso or ""

import hashlib
def code_sha(path_or_text, is_text=False):
    """sha256 of a page without its DATA/META JSON: detects hand edits that the template does not have."""
    try: t = path_or_text if is_text else open(path_or_text, encoding="utf-8").read()
    except Exception: return None
    t = re.sub(r"var DATA = .*?;\nvar META = .*?;\n", "", t, count=1, flags=re.S)
    return hashlib.sha256(t.encode("utf-8")).hexdigest()

def render(tpl_name, data, meta, out_path, rewrite_main=False):
    t = open(os.path.join(HERE, "templates", tpl_name), encoding="utf-8").read()
    assert t.count("__DATA__") == 1 and t.count("__META__") == 1, "template placeholders missing"
    if rewrite_main:   # v2 template served from the site root (only when pages.main.layers is switched on)
        t = t.replace('"../img/', '"img/').replace("'../img/", "'img/").replace("(../img/", "(img/")
        t = t.replace('href="vendor/', 'href="vendor/').replace('"data/', '"v2/data/').replace("'data/", "'v2/data/")
        t = t.replace('https://shokhzod2202.github.io/halal-shops-map/v2/', 'https://shokhzod2202.github.io/halal-shops-map/')
    t = t.replace("__DATA__", js(data), 1).replace("__META__", js(meta), 1)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path + ".tmp", "w", encoding="utf-8") as f: f.write(t)
    os.replace(out_path + ".tmp", out_path)
    return len(t)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default=None); ap.add_argument("--no-photos", action="store_true")
    ap.add_argument("--force-fail", action="append", default=[], help="treat this source's crawl as failed (testing)")
    ap.add_argument("--accept-hand-edits", action="store_true", help="overwrite pages even if they were edited by hand")
    ap.add_argument("--keep-dates", action="store_true", help="do not touch heartbeat (used for the reproduction check)")
    a = ap.parse_args()
    status = jload(os.path.join(SNAP, "status.json"), {}) or {}
    status.setdefault("sources", {})
    run_iso = now_kst().isoformat(timespec="seconds")
    snaps = {}
    for kind in CFG["sources"]:
        last = jload(os.path.join(SNAP, kind + ".json"))
        st = status["sources"].setdefault(kind, {})
        cand = None
        if a.candidates:
            cand = jload(os.path.join(a.candidates, kind + ".result.json"))
            if kind in a.force_fail: cand = {"status": "failed", "error": "forced failure (test)"}
            ok, reason, recs = gate(kind, cand, last)
            st.update(last_attempt=run_iso, last_result=reason, ok=ok)
            if ok:
                by = {}
                for r in recs: by[r["province"]] = by.get(r["province"], 0) + 1
                new = {"source": "Muslim Vegukin mini-app places API (%s%s)" % (CFG["api"]["base"], CFG["api"]["nearby_path"]),
                       "kind": kind, "total": len(recs), "app_stated_total": (cand.get("stats") or {}).get("app_stated_total"),
                       "by_province": {k: by[k] for k in ORDER if k in by}, "fetched": cand.get("finished") or run_iso,
                       "requests": cand.get("requests"), "records": recs}
                old_ids = {r["id"] for r in (last or {}).get("records") or []}; new_ids = {r["id"] for r in recs}
                st.update(added=sorted(new_ids - old_ids), removed=sorted(old_ids - new_ids))
                changed = (last or {}).get("records") != recs
                if changed or not last: jdump(new, os.path.join(SNAP, kind + ".json"))
                st.update(last_success=run_iso, count=len(recs), data_changed=bool(changed))
                last = new if changed or not last else last
                if changed or not st.get("data_date"): st["data_date"] = run_iso
                st["checked"] = run_iso
            print("%-12s %s" % (kind, reason))
        snaps[kind] = last
        if not last: print("FATAL: no snapshot for", kind); sys.exit(2)
    # photos for new shops (non-fatal)
    if not a.no_photos:
        budget = [40]; res = {}
        for kind, K in CFG["sources"].items():
            if not K["photos"]: continue
            for r in snaps[kind]["records"]:
                x = ensure_photo(r, budget); res[x] = res.get(x, 0) + 1
        print("photos:", res)
    # meta
    def src_entry(kind):
        st = status["sources"].get(kind, {})
        date = st.get("checked") or snaps[kind].get("fetched")
        e = {"name": CFG["sources"][kind]["label"], "date": "checked " + fmt_date(date) if date else ""}
        if st.get("ok") is False: e.update(note="latest refresh failed, showing data from " + fmt_date(st.get("last_success") or snaps[kind].get("fetched")), warn=1)
        return e
    cis = jload(os.path.join(SNAP, "cis-shops.json"))
    official = jload(os.path.join(SNAP, "official_status.json"), {}) or {}
    upd = status.get("site_data_updated") or snaps["shops"].get("fetched")
    if a.candidates and status["sources"].get("shops", {}).get("ok"): upd = run_iso
    status["site_data_updated"] = upd
    base_sources = [src_entry("shops"), {"name": "Russian/Uzbek shops (Haydar Inc research)", "date": fmt_date(cis.get("dataset_date", "2026-12-14")), "note": "fixed list, edited by hand"}]
    def page(p):
        f = CFG["pages"][p]
        data = {"shops": map_rows(snaps["shops"], "shops"), "restaurants": map_rows(snaps["restaurants"], "restaurants") if f["restaurants"] else [], "cis": cis_rows()}
        srcs = list(base_sources)
        if f["restaurants"]: srcs.insert(1, src_entry("restaurants"))
        if f["layers"]:
            for o in official.get("sources", []):
                e = {"name": o["name"], "date": o.get("snapshot_label") or fmt_date(o.get("snapshot_date", ""))}
                if o.get("newer_available"): e.update(note="newer official release: " + fmt_date(o["newer_available"]) + ", map still uses this snapshot")
                srcs.append(e)
        return data, {"updated": fmt_date(upd), "updated_iso": upd, "sources": srcs}
    # research-layer snapshots (v2/data): never written here, but must exist and be valid JSON
    for f in CFG.get("layer_data_files", []):
        fp = os.path.join(ROOT, "v2", "data", f)
        try: json.load(open(fp, encoding="utf-8"))
        except Exception as e: print("BUILD ERROR: layer snapshot missing or invalid:", f, e); sys.exit(2)
    try:
        for p, tpl, out in (("main", "main.html", "index.html"), ("v2", "v2.html", os.path.join("v2", "index.html"))):
            data, meta = page(p)
            out_abs = os.path.join(ROOT, out)
            rec = (status.get("pages") or {}).get(p, {}).get("code_sha256")
            try: before = open(out_abs, encoding="utf-8").read()
            except Exception: before = None
            cur = code_sha(before, True) if before is not None else None
            use_tpl = tpl   # main page is built from templates/main.html (new design since 2026-12-17); v2.html only builds /v2/
            n = render(use_tpl, data, meta, os.path.join(ROOT, out), rewrite_main=(p == "main" and use_tpl == "v2.html"))
            new_sha = code_sha(out_abs)
            if rec and cur and cur != rec and cur != new_sha and not a.accept_hand_edits:
                if before is not None: open(out_abs, "w", encoding="utf-8").write(before)   # put the hand-edited page back
                print("BUILD ERROR: %s was edited by hand since the last automatic build (its code no longer matches automation/templates). "
                      "Copy the change into automation/templates/%s (or run with --accept-hand-edits), otherwise this rebuild would undo it." % (out, "v2.html" if p == "v2" else "main.html"))
                sys.exit(3)
            print("built %-14s %7d bytes  shops=%d restaurants=%d cis=%d" % (out, n, len(data["shops"]), len(data["restaurants"]), len(data["cis"])))
            status.setdefault("pages", {})[p] = {"shops": len(data["shops"]), "restaurants": len(data["restaurants"]), "cis": len(data["cis"]), "code_sha256": code_sha(out_abs)}
    except Exception as e:
        print("BUILD ERROR:", type(e).__name__, e); sys.exit(2)
    if not a.keep_dates: status["last_run"] = run_iso
    status["note"] = "Written by automation/build_site.py on every run (also keeps the scheduled workflows active)."
    jdump(status, os.path.join(SNAP, "status.json"))
    failed = [k for k, v in status["sources"].items() if v.get("ok") is False and k in CFG["sources"]]
    open(os.path.join(SNAP, ".failed_sources"), "w").write(",".join(failed))
if __name__ == "__main__": main()
