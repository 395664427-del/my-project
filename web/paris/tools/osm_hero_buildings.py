#!/usr/bin/env python3
"""Extract single-building footprints within 300 m of Place de la République.

Preferred source: OpenStreetMap `building` ways/relations around the square.
Because the only reachable Overpass mirror (maps.mail.ru) answers big geometry
queries with 504, this script tries OSM first and falls back to the authoritative
**Cadastre Etalab** footprints (the source OSM imports Paris buildings from).
Every feature carries a `source` property; nothing is synthesised.

Usage:
    python3 tools/osm_hero_buildings.py            # try OSM, fall back to cadastre
    python3 tools/osm_hero_buildings.py --source cadastre
"""
import argparse
import glob
import gzip
import json
import math
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
PARIS = os.path.dirname(HERE)
RAW = os.path.join(PARIS, "data", "osm", "raw")
OUT = os.path.join(PARIS, "data", "osm", "hero-buildings.geojson")

LAT0, LON0 = 48.8675, 2.3633
MX_LON, MX_LAT = 73100.0, 110540.0
CENTER_LATLON = (48.86762, 2.36385)     # real square centre
RADIUS_M = 300.0
OVERPASS = "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")


def xy(lon, lat):
    return ((lon - LON0) * MX_LON, (LAT0 - lat) * MX_LAT)


def inside(lon, lat, radius=RADIUS_M):
    x, z = xy(lon, lat)
    cx, cz = xy(CENTER_LATLON[1], CENTER_LATLON[0])
    return math.hypot(x - cx, z - cz) <= radius


def fetch_osm():
    d = 0.0028
    s, n = CENTER_LATLON[0] - d, CENTER_LATLON[0] + d
    w, e = CENTER_LATLON[1] - 0.0042, CENTER_LATLON[1] + 0.0042
    q = (f'[out:json][timeout:180];('
         f'way["building"]({s},{w},{n},{e});'
         f'relation["building"]({s},{w},{n},{e}););out geom;')
    out = os.path.join(RAW, "osm_hero_buildings.json")
    print(f"trying OSM Overpass for {e - w:.4f} x {n - s:.4f} deg ...", flush=True)
    try:
        r = subprocess.run(["curl", "-s", "--max-time", "300", "-A", UA,
                            "--data-urlencode", "data=" + q, OVERPASS,
                            "-o", out, "-w", "%{http_code}"],
                           capture_output=True, text=True, timeout=320)
        code = r.stdout.strip()
    except Exception as ex:
        print(f"  OSM request failed: {ex}")
        return None
    try:
        d = json.load(open(out))
        els = d.get("elements", [])
        print(f"  OSM returned {code}, {len(els)} elements")
        if code == "200" and els:
            return d
    except Exception:
        print(f"  OSM returned {code} without usable JSON")
    return None


def from_osm(d):
    feats = []
    for el in d.get("elements", []):
        if el.get("type") != "way":
            continue
        geom = el.get("geometry") or []
        if len(geom) < 4:
            continue
        ring = [[g["lon"], g["lat"]] for g in geom]
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        if not any(inside(p[0], p[1]) for p in ring):
            continue
        x, z = xy(ring[0][0], ring[0][1])
        feats.append({
            "type": "Feature",
            "id": f"osm-{el['id']}",
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {
                "source": "OpenStreetMap (Overpass, ODbL 1.0)",
                "osm_id": el["id"],
                "name": (el.get("tags") or {}).get("name") or "",
                "building": (el.get("tags") or {}).get("building") or "",
                "x": round(x, 1), "z": round(z, 1),
            },
        })
    return feats, "OpenStreetMap via Overpass (maps.mail.ru mirror), ODbL 1.0"


def from_cadastre():
    feats = []
    for fn in sorted(glob.glob(os.path.join(RAW, "cadastre_bati_*.geojson.gz"))):
        raw = open(fn, "rb").read()
        try:
            data = gzip.decompress(raw)
        except Exception:
            data = raw
        d = json.loads(data)
        commune = os.path.basename(fn).split("_")[-1].split(".")[0]
        for f in d.get("features", []):
            g = f["geometry"]
            polys = ([g["coordinates"]] if g["type"] == "Polygon"
                     else g["coordinates"] if g["type"] == "MultiPolygon" else [])
            for poly in polys:
                ring = poly[0]
                if len(ring) < 3:
                    continue
                if not any(inside(p[0], p[1]) for p in ring):
                    continue
                r = [[round(p[0], 7), round(p[1], 7)] for p in ring]
                if r[0] != r[-1]:
                    r.append(r[0])
                cx = sum(p[0] for p in ring) / len(ring)
                cz = sum(p[1] for p in ring) / len(ring)
                x, z = xy(cx, cz)
                p = f.get("properties") or {}
                feats.append({
                    "type": "Feature",
                    "id": f"cadastre-{commune}-{len(feats) + 1}",
                    "geometry": {"type": "Polygon", "coordinates": [r]},
                    "properties": {
                        "source": "Cadastre Etalab (Licence Ouverte 2.0)",
                        "commune": p.get("commune") or commune,
                        "cadastre_type": p.get("type") or "",
                        "name": p.get("nom") or "",
                        "updated": p.get("updated") or "",
                        "x": round(x, 1), "z": round(z, 1),
                    },
                })
    return feats, ("Cadastre Etalab — assemblée unique des parcelles cadastrales "
                   "(Licence Ouverte 2.0); sidecar fallback / comparison layer for the "
                   "OSM hero footprints.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["auto", "osm", "cadastre"], default="auto")
    ap.add_argument("--out", default=None, help="output GeoJSON path")
    args = ap.parse_args()
    global OUT
    if args.out:
        OUT = args.out
    feats, src = [], ""
    if args.source in ("auto", "osm"):
        d = fetch_osm()
        if d:
            feats, src = from_osm(d)
            print(f"  kept {len(feats)} OSM buildings within {RADIUS_M:.0f} m")
    if not feats:
        if args.source == "osm":
            raise SystemExit("OSM unavailable; refusing to fall back (--source osm)")
        feats, src = from_cadastre()
        print(f"  kept {len(feats)} cadastre buildings within {RADIUS_M:.0f} m")
    if not feats:
        raise SystemExit("no building footprint source available")
    fc = {
        "type": "FeatureCollection",
        "name": "republique-hero-buildings-300m",
        "center": {"lat": CENTER_LATLON[0], "lon": CENTER_LATLON[1]},
        "radius_m": RADIUS_M,
        "origin": {"lat": LAT0, "lon": LON0},
        "local_m_formula": "x=(lon-2.3633)*73100, z=(48.8675-lat)*110540",
        "source": src,
        "license": "ODbL 1.0 / Licence Ouverte 2.0 — see feature properties",
        "count": len(feats),
        "features": feats,
    }
    fc["name"] = os.path.splitext(os.path.basename(OUT))[0]
    with open(OUT, "w") as f:
        json.dump(fc, f, ensure_ascii=False)
    print(f"wrote {OUT}: {len(feats)} features ({os.path.getsize(OUT) // 1024} KB)")
    print(f"source: {src}")


if __name__ == "__main__":
    main()
