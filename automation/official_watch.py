#!/usr/bin/env python3
"""Monthly watcher for the official statistics behind the /v2/ research layers.

For each source (automation/official_sources.json) it fetches the publisher's list page and finds the
newest release date. Each source is checked independently; a failure keeps the previous result.
It NEVER modifies the layer data (v2/data/*.json): those snapshots stay until rebuilt on purpose.
Writes snapshots/official_status.json. Exit 0 always; the number of failed checks is printed and
written to snapshots/.official_failed for the workflow.
"""
import json, os, re, time, datetime, urllib.request, html
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
KST = datetime.timezone(datetime.timedelta(hours=9))
CONF = json.load(open(os.path.join(HERE, "official_sources.json"), encoding="utf-8"))["sources"]
OUT = os.path.join(ROOT, "snapshots", "official_status.json")
prev = {}
try: prev = {s["id"]: s for s in json.load(open(OUT, encoding="utf-8")).get("sources", [])}
except Exception: pass
_cache = {}
def fetch(url):
    if url in _cache: return _cache[url]
    last = None
    for i in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; HaydarBusinessStatistics-watcher/1.0)", "Accept-Language": "ko,en;q=0.8"})
            _cache[url] = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
            return _cache[url]
        except Exception as e:
            last = e; time.sleep(10)
    _cache[url] = None
    raise last
def to_date(kind, g):
    import calendar
    if kind == "year_month_end": y, m = int(g[0]), int(g[1]); return datetime.date(y, m, calendar.monthrange(y, m)[1])
    if kind == "yy_m_d": return datetime.date(2000 + int(g[0]), int(g[1]), int(g[2]))
    if kind == "yyyymmdd": return datetime.date(int(g[0][:4]), int(g[0][4:6]), int(g[0][6:8]))
    if kind == "yy_quarter": y, q = 2000 + int(g[0]), int(g[1]); m = 3 * q; return datetime.date(y, m, calendar.monthrange(y, m)[1])
    if kind == "year_quarter": y, q = int(g[0]), int(g[1]); m = 3 * q; return datetime.date(y, m, calendar.monthrange(y, m)[1])
    raise ValueError(kind)
now = datetime.datetime.now(KST).isoformat(timespec="seconds")
out, failed = [], 0
for s in CONF:
    r = dict(prev.get(s["id"], {})); r.update(id=s["id"], name=s["name"], snapshot_date=s["snapshot_date"], snapshot_label=s.get("snapshot_label"), used_by=s.get("used_by"), url=s["watch"]["url"], checked=now)
    try:
        page = fetch(s["watch"]["url"])
        if page is None: raise RuntimeError("page could not be fetched (cached failure)")
        page2 = html.unescape(page)
        dates = []
        for txt in (page, page2):
            for m in re.finditer(s["watch"]["pattern"], txt):
                try: dates.append(to_date(s["watch"]["kind"], m.groups()))
                except Exception: pass
        if not dates: raise RuntimeError("no release title matched (page layout may have changed)")
        latest = max(d for d in dates if d.year >= 2000)
        r.update(ok=True, latest_release=latest.isoformat(), error=None, last_ok=now)
        if os.environ.get("GITHUB_ACTIONS"): r["ci_ok_ever"] = True
        snap = datetime.date.fromisoformat(s["snapshot_date"])
        r["newer_available"] = latest.isoformat() if latest > snap else None
        print("OK   %-12s snapshot %s, latest published %s%s" % (s["id"], s["snapshot_date"], latest, "  <- newer" if latest > snap else ""))
    except Exception as e:
        failed += 1
        r.update(ok=False, error="%s: %s" % (type(e).__name__, str(e)[:200]))
        r["consecutive_failures"] = int(prev.get(s["id"], {}).get("consecutive_failures") or 0) + 1
        print("FAIL %-12s %s" % (s["id"], r["error"]))
    if r.get("ok"): r["consecutive_failures"] = 0
    out.append(r)
json.dump({"checked": now, "note": "Written by automation/official_watch.py. Layer data in v2/data/ is a fixed snapshot; this file only records whether newer official releases exist.", "sources": out},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
# alert only when a check has failed on 2+ consecutive runs (gov sites have short outages)
# sources that have never worked from GitHub's servers (some Korean sites block foreign IPs) only get a note, no alert
for r in out:
    if not r.get("ok") and os.environ.get("GITHUB_ACTIONS") and not r.get("ci_ok_ever"): r["note"] = "not reachable from GitHub servers; snapshot kept"
persistent = [r["id"] for r in out if not r.get("ok") and r.get("consecutive_failures", 0) >= 2 and r.get("ci_ok_ever")]
open(os.path.join(ROOT, "snapshots", ".official_failed"), "w").write(",".join(persistent))
print("failed now: %d, failing 2+ runs in a row: %s" % (failed, persistent or "none"))

json.dump({"checked": now, "note": "Written by automation/official_watch.py. Layer data in v2/data/ is a fixed snapshot; this file only records whether newer official releases exist.", "sources": out}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
