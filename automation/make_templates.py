#!/usr/bin/env python3
"""One-time: turn the live pages into versioned templates (DATA -> __DATA__, add META hooks)."""
import re, sys, os
SRC = sys.argv[1]; OUT = sys.argv[2]
os.makedirs(OUT, exist_ok=True)
CSS = ('.dupd{font-size:12px;color:#5b6577;margin:10px 2px 2px}\n'
       '.srcs{margin-top:14px;font-size:12px;color:#5b6577;line-height:1.45}\n'
       '.srcs h3{margin-bottom:6px}\n.srcs div{padding:3px 0;border-bottom:1px solid #eef0f4}\n.srcs b{color:#2b3445;font-weight:600}\n.srcs .warn{color:#b45309}\n')
FUNCS = r'''function metaNote(){ return (typeof META!=="undefined" && META && META.updated) ? '<div class="dupd">Data updated: '+esc(META.updated)+'</div>' : ""; }
function metaSources(){ if (typeof META==="undefined" || !META || !META.sources || !META.sources.length) return "";
  return '<div class="srcs"><h3>Data sources &middot; dates</h3>'+META.sources.map(function(s){ return '<div><b>'+esc(s.name)+'</b>: '+esc(s.date||"")+(s.note?' <span class="'+(s.warn?"warn":"")+'">('+esc(s.note)+')</span>':'')+'</div>'; }).join("")+'</div>'; }
'''
OLD_ERR = '''lmap.on("error", function(e){ var msg = String(e && e.error && (e.error.message||e.error));
  if (!window.__fallback && !lmap.isStyleLoaded() && /Failed to fetch|NetworkError|style|40\\d|50\\d/i.test(msg)) { window.__fallback = 1; lmap.setStyle(OSM_STYLE); } });'''
NEW_ERR = '''/* Free, key-less basemaps with automatic fallback: OpenFreeMap vector -> OpenStreetMap raster -> CARTO raster */
var CARTO_STYLE = {version:8, sources:{carto:{type:"raster", tiles:["https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png","https://b.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png","https://c.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"], tileSize:256, maxzoom:19, attribution:"&copy; OpenStreetMap contributors &copy; CARTO"}}, layers:[{id:"carto", type:"raster", source:"carto"}]};
var BASEMAPS = [OSM_STYLE, CARTO_STYLE], __bmErr = 0, __bmOk = 0, __bmT0 = Date.now();
function nextBasemap(){ var s = BASEMAPS[window.__fallback||0]; if (!s) return; window.__fallback = (window.__fallback||0)+1; __bmErr = 0; __bmOk = 0; __bmT0 = Date.now(); try { lmap.setStyle(s); } catch(_){} }
lmap.on("error", function(e){ var msg = String(e && e.error && (e.error.message||e.error));
  if (!/Failed to fetch|NetworkError|style|40\\d|50\\d|load/i.test(msg)) return;
  if (!lmap.isStyleLoaded()) { nextBasemap(); return; }
  if (e.sourceId || e.tile) { __bmErr++; if (__bmErr >= 12 && __bmOk < 3 && Date.now()-__bmT0 < 20000) nextBasemap(); } });
lmap.on("data", function(e){ if (e && e.dataType==="source" && e.tile) __bmOk++; });
setTimeout(function(){ if (!window.__fallback && !lmap.isStyleLoaded()) nextBasemap(); }, 12000);'''
def conv(src, dst):
    t = open(src, encoding='utf-8').read()
    t, n = re.subn(r'var DATA = .*?;\nvar LABEL_ZOOM', lambda m: 'var DATA = __DATA__;\nvar META = __META__;\nvar LABEL_ZOOM', t, count=1, flags=re.S); assert n == 1
    def rep(a, b):
        nonlocal t
        assert t.count(a) == 1, (t.count(a), a[:80]); t = t.replace(a, b)
    rep('.closestats{', CSS + '.closestats{')
    rep('function buildStats(){', FUNCS + 'function buildStats(){')
    rep("'<h3>By province &middot; tap to show on map</h3>", "metaNote() + '<h3>By province &middot; tap to show on map</h3>")
    i = t.index("'<div class=\"brandfoot\">"); t = t[:i] + 'metaSources() + ' + t[i:]
    rep(OLD_ERR, NEW_ERR)
    open(dst, 'w', encoding='utf-8').write(t); print(dst, len(t))
conv(SRC + '/index.html', OUT + '/main.html')
conv(SRC + '/v2/index.html', OUT + '/v2.html')
