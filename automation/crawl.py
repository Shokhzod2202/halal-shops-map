#!/usr/bin/env python3
"""Polite, read-only crawler for the Muslim Vegukin places API.

Usage: crawl.py <kind> <out.json>      kind = shops | restaurants (see config.json)

The API only offers "nearest 10 places" (kNN, no pagination), so we snowball:
query at seed points + every known place's coordinates, and at each newly found place.
A query is skipped when its 10 nearest places are already provably known
(covered by an earlier query's disc), which keeps the request count low.

Never raises: always writes <out.json> with {"status": "ok"|"failed", ...}.
The publish step decides (with sanity gates) whether to use the result.
Field names are mapped tolerantly so renamed / extra API fields do not crash the build.
"""
import json, os, sys, time, math, random, urllib.request, urllib.parse, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CFG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
A = CFG["api"]

def now(): return time.strftime("%Y-%m-%dT%H:%M:%S%z")
def log(*a): print(now(), *a, flush=True)

# ---------- tolerant field mapping ----------
ALIASES = {
  "id": ["id", "_id", "place_id", "placeId", "pk", "uuid"],
  "name": ["name", "title", "placeName", "place_name", "name_uz", "nameUz", "name_en"],
  "address": ["address", "addr", "fullAddress", "full_address", "location_address", "road_address", "roadAddress"],
  "lat": ["lat", "latitude", "y", "Lat", "Latitude"],
  "lon": ["lon", "lng", "long", "longitude", "x", "Lon", "Lng", "Longitude"],
  "city": ["city", "region", "area", "town"],
  "phone": ["phone", "phoneNumber", "phone_number", "tel", "contact_phone"],
  "telegramUrl": ["telegramUrl", "telegram_url", "telegram", "tg"],
  "instagramUrl": ["instagramUrl", "instagram_url", "instagram"],
  "tiktokUrl": ["tiktokUrl", "tiktok_url", "tiktok"],
  "menuUrl": ["menuUrl", "menu_url", "menu"],
  "naverMapUrl": ["naverMapUrl", "naver_map_url", "naverMap", "naver_map"],
  "kakaoMapUrl": ["kakaoMapUrl", "kakao_map_url", "kakaoMap", "kakao_map"],
  "ownerNote": ["ownerNote", "owner_note", "note", "hours", "workingHours", "working_hours", "description"],
  "averageRating": ["averageRating", "average_rating", "rating", "avgRating"],
  "reviewCount": ["reviewCount", "review_count", "reviews_count", "reviewsCount"],
  "buildingType": ["buildingType", "building_type", "type", "category"],
  "photo": ["photo", "photoUrl", "photo_url", "image", "imageUrl", "image_url", "picture", "cover"],
}
def pick(rec, key):
    for k in ALIASES[key]:
        if k in rec and rec[k] not in (None, ""): return rec[k]
    lk = {str(k).lower(): v for k, v in rec.items()}
    for k in ALIASES[key]:
        v = lk.get(k.lower())
        if v not in (None, ""): return v
    return None
def to_float(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except Exception: return None
def normalize(rec):
    """Map one raw API record to our canonical field names. Returns None if unusable."""
    if not isinstance(rec, dict): return None
    if isinstance(rec.get("location"), dict):   # nested {location:{lat,lon}} tolerated
        rec = dict(rec, **{k: v for k, v in rec["location"].items() if k not in rec})
    if isinstance(rec.get("coordinates"), (list, tuple)) and len(rec["coordinates"]) == 2 and pick(rec, "lat") is None:
        rec = dict(rec, lon=rec["coordinates"][0], lat=rec["coordinates"][1])
    out = {k: pick(rec, k) for k in ALIASES}
    out["lat"], out["lon"] = to_float(out["lat"]), to_float(out["lon"])
    if out["id"] is None or not out["name"] or out["lat"] is None or out["lon"] is None: return None
    out["id"] = str(out["id"])
    for k in ("name", "address", "city", "phone", "ownerNote"):
        if out[k] is not None and not isinstance(out[k], str): out[k] = str(out[k])
    return out
def extract_places(body):
    if isinstance(body, list): return body
    if isinstance(body, dict):
        for k in ("places", "data", "results", "items", "rows", "list"):
            v = body.get(k)
            if isinstance(v, list): return v
            if isinstance(v, dict):
                r = extract_places(v)
                if r: return r
    return None   # unknown shape

# ---------- HTTP with timeout, retries, backoff, polite pacing ----------
class Http:
    def __init__(self):
        self.requests = 0; self.last = 0.0; self.errors = 0
        self.interval = float(os.environ.get("CRAWL_INTERVAL") or A["interval_seconds"])
        self.max_requests = int(os.environ.get("CRAWL_MAX_REQUESTS") or A["max_requests_per_run"])
        self.deadline = time.time() + float(os.environ.get("CRAWL_MAX_MINUTES") or A["max_minutes"]) * 60
    def get(self, path, params=None):
        url = (os.environ.get("VEGUKIN_API_BASE") or A["base"]).rstrip("/") + path + ("?" + urllib.parse.urlencode(params) if params else "")
        backoff = 30
        for attempt in range(A["retries"]):
            if self.requests >= self.max_requests: raise RuntimeError("request budget exhausted (%d)" % self.requests)
            if time.time() > self.deadline: raise RuntimeError("time budget exhausted")
            wait = self.last + self.interval - time.time()
            if wait > 0: time.sleep(wait)
            self.last = time.time(); self.requests += 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": A["user_agent"], "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=A["timeout_seconds"]) as r:
                    return json.loads(r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as e:
                code = e.code; msg = "HTTP %d" % code
            except Exception as e:
                code = 0; msg = "%s: %s" % (type(e).__name__, str(e)[:150])
            self.errors += 1
            log("request failed (%s) attempt %d %s" % (msg, attempt + 1, path))
            if code in (400, 401, 403, 404, 410) and attempt >= 1: break
            sleep = (600 if code == 429 else backoff) * (1 + random.random() * 0.2)
            if time.time() + sleep > self.deadline: break
            time.sleep(sleep); backoff = min(backoff * 2, 900)
        raise RuntimeError("giving up on %s after retries (%s)" % (path, msg))

def hav_km(a_lat, a_lon, b_lat, b_lon):
    p = math.pi / 180
    h = math.sin((b_lat - a_lat) * p / 2) ** 2 + math.cos(a_lat * p) * math.cos(b_lat * p) * math.sin((b_lon - a_lon) * p / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))

def crawl(kind):
    K = CFG["sources"][kind]; bt = K["building_type"]; limit = A["results_per_query"]
    http = Http()
    stats = None
    try:
        s = http.get(A["stats_path"])
        st = s.get("stats", s) if isinstance(s, dict) else {}
        by = st.get("places_by_type") or st.get("placesByType") or {}
        stats = {"app_stated_total": by.get(bt), "raw": st}
    except Exception as e:
        log("stats endpoint failed (non-fatal):", e)
    seeds = [tuple(x) for x in A["seeds"]]
    last = os.path.join(ROOT, "snapshots", kind + ".json")
    if os.path.exists(last):
        try:
            for r in json.load(open(last, encoding="utf-8"))["records"]:
                if r.get("lat") is not None: seeds.append(("known " + str(r["id"]), r["lat"], r["lon"]))
        except Exception as e: log("could not read last snapshot (non-fatal):", e)
    places = {}; queried = []   # (lat, lon, radius_km) ; radius=inf if fewer than limit returned
    queue = list(seeds); done = set(); shape_errors = 0; raw_dropped = 0
    def covered(lat, lon):
        known = sorted(hav_km(lat, lon, p["lat"], p["lon"]) for p in places.values())
        if len(known) < limit: return False
        R = known[limit - 1]
        return any(hav_km(lat, lon, q[0], q[1]) + R <= q[2] - 0.001 for q in queried)
    while queue:
        label, lat, lon = queue.pop(0)
        k = "%.4f,%.4f" % (lat, lon)
        if k in done: continue
        done.add(k)
        if covered(lat, lon): continue
        body = http.get(A["nearby_path"], {"lat": lat, "lon": lon, "building_type": bt, "limit": limit})
        lst = extract_places(body)
        if lst is None:
            shape_errors += 1
            if shape_errors >= 3: raise RuntimeError("API response shape not recognised: %s" % str(body)[:200])
            continue
        dists = []
        for raw in lst:
            p = normalize(raw)
            if p is None: raw_dropped += 1; continue
            if p.get("buildingType") not in (None, bt): continue
            dists.append(hav_km(lat, lon, p["lat"], p["lon"]))
            if p["id"] not in places:
                places[p["id"]] = p; queue.append(("place " + p["id"], p["lat"], p["lon"]))
        queried.append((lat, lon, max(dists) if len(lst) >= limit and dists else float("inf")))
        if http.requests % 20 == 0: log("%s: %d places, %d requests, queue %d" % (kind, len(places), http.requests, len(queue)))
    return places, stats, http, raw_dropped

def main():
    kind, out = sys.argv[1], sys.argv[2]
    t0 = time.time(); res = {"kind": kind, "started": now()}
    try:
        places, stats, http, dropped = crawl(kind)
        res.update(status="ok", places=sorted(places.values(), key=lambda p: p["id"]), stats=stats,
                   requests=http.requests, request_errors=http.errors, dropped_unusable_records=dropped)
        log("%s done: %d places, %d requests in %.0f min" % (kind, len(places), http.requests, (time.time() - t0) / 60))
    except Exception as e:
        res.update(status="failed", error="%s: %s" % (type(e).__name__, e))
        log("%s FAILED: %s" % (kind, res["error"]))
    res["finished"] = now()
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False)
if __name__ == "__main__": main()
