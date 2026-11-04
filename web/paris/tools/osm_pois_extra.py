#!/usr/bin/env python3
"""Build `data/osm/pois.extra.json` — real OSM POIs in the demo layout schema.

Schema is the one used by `data/layout.json.pois`: [{id, kind, name, x, z, yaw}].
Coordinates follow CONTRACT §2.1 (x = east metres, z = south metres from
48.8675 N / 2.3633 E). Only x in [-650,650] and z in [-663,663] is kept.

Inputs: every Overpass response in data/osm/raw/ (osm_plaza_*.json,
osm_poi_*.json, osm_core_pois*.json, osm_pois_merged.json). Elements are merged
by (type,id), so re-running after more tiles arrive is idempotent.

Output: data/osm/pois.extra.json  +  data/osm/pois.extra.meta.json (source/licence)
"""
import glob
import json
import math
import os
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
PARIS = os.path.dirname(HERE)
RAW = os.path.join(PARIS, "data", "osm", "raw")
OUT = os.path.join(PARIS, "data", "osm", "pois.extra.json")
OUT_META = os.path.join(PARIS, "data", "osm", "pois.extra.meta.json")

LAT0, LON0 = 48.8675, 2.3633
MX_LON, MX_LAT = 73100.0, 110540.0
XMIN, XMAX, ZMIN, ZMAX = -650.0, 650.0, -663.0, 663.0
SQ_C = (40.0, -13.0)          # real Place de la République centroid (BD TOPO)

# POI kinds allowed by CONTRACT §2.3 / layout.json
KIND_OF_AMENITY = {
    "fountain": "fountain", "bench": "bench", "cafe": "cafe", "restaurant": "cafe",
    "police": "police", "bus_station": "bus",
}   # marketplace is a market, not a kiosk — not mapped
KIND_OF_SHOP = {"kiosk": "kiosk", "newsagent": "kiosk"}


def xy(lon, lat):
    return ((lon - LON0) * MX_LON, (LAT0 - lat) * MX_LAT)


def kind_of(tags):
    if tags.get("railway") == "subway_entrance":
        return "metro"
    if tags.get("memorial") in ("plaque", "stolperstein", "blue_plaque"):
        return None          # wall plaques / stumbling stones are not 3D landmarks
    if "Fontaine" in (tags.get("name") or "") and tags.get("tourism") == "artwork":
        return "fountain"
    if tags.get("amenity") in KIND_OF_AMENITY:
        return KIND_OF_AMENITY[tags["amenity"]]
    if tags.get("shop") in KIND_OF_SHOP:
        return KIND_OF_SHOP[tags["shop"]]
    if tags.get("highway") == "bus_stop":
        return "bus"
    if tags.get("tourism") == "artwork":
        return "artwork"
    if tags.get("historic") in ("monument", "memorial", "statue", "city_gate", "ruins"):
        return "monument"
    if tags.get("memorial") in ("statue", "bust", "war_memorial"):
        return "monument"
    return None


def load_elements():
    els = {}
    files = (glob.glob(os.path.join(RAW, "osm_plaza_*.json")) +
             glob.glob(os.path.join(RAW, "osm_poi_*.json")) +
             glob.glob(os.path.join(RAW, "osm_pois_*.json")) +
             glob.glob(os.path.join(RAW, "osm_core_pois*.json")))
    used, bad = [], []
    for fn in sorted(files):
        try:
            d = json.load(open(fn))
        except Exception:
            bad.append(os.path.basename(fn))
            continue
        if not d.get("elements"):
            bad.append(os.path.basename(fn))
            continue
        used.append(os.path.basename(fn))
        for el in d["elements"]:
            els[(el["type"], el["id"])] = el
    return els, used, bad


def main():
    els, used, bad = load_elements()
    # station footprints (BD TOPO) only used to name metro entrances
    stations = []
    bd = os.path.join(RAW, "bdtopo_equipement_de_transport.geojson")
    if os.path.exists(bd):
        d = json.load(open(bd))
        for f in d.get("features", []):
            p = f["properties"]
            if p.get("nature") != "Station de métro":
                continue
            g = f["geometry"]
            pts = []

            def walk(c):
                if isinstance(c[0], (int, float)):
                    pts.append(c)
                else:
                    for x in c:
                        walk(x)

            walk(g["coordinates"])
            if not pts:
                continue
            lon = sum(q[0] for q in pts) / len(pts)
            lat = sum(q[1] for q in pts) / len(pts)
            stations.append((*xy(lon, lat), p.get("toponyme") or "Métro"))

    pois = []
    src_count = Counter()
    for (etype, _eid), el in els.items():
        tags = el.get("tags") or {}
        kind = kind_of(tags)
        if not kind:
            continue
        if etype == "node":
            lon, lat = el.get("lon"), el.get("lat")
            if lon is None or lat is None:
                continue
            x, z = xy(lon, lat)
        else:
            geom = el.get("geometry") or []
            pts = [xy(g["lon"], g["lat"]) for g in geom if "lon" in g]
            if not pts:
                continue
            x = sum(p[0] for p in pts) / len(pts)
            z = sum(p[1] for p in pts) / len(pts)
        if not (XMIN <= x <= XMAX and ZMIN <= z <= ZMAX):
            continue
        name = tags.get("name") or ""
        if kind == "metro":
            ref = tags.get("ref")
            near = min(stations, key=lambda s: math.hypot(s[0] - x, s[1] - z), default=None)
            if near and math.hypot(near[0] - x, near[1] - z) < 260:
                name = f"{near[2]} · 出口 {ref}" if ref else near[2]
            elif not name:
                name = "Métro"
        elif not name:
            name = {"cafe": "Café", "bench": "Banc", "bus": "Arrêt de bus",
                    "fountain": "Fontaine", "artwork": "Œuvre d'art",
                    "police": "Commissariat", "monument": "Monument",
                    "kiosk": "Kiosque"}.get(kind, kind)
        dist = math.hypot(x - SQ_C[0], z - SQ_C[1])
        pois.append({"kind": kind, "name": name, "x": x, "z": z,
                     "yaw": 0, "_tags": tags, "_d": dist})
        src_count[kind] += 1

    # dedupe: same kind + same name within 15 m (OSM has duplicate entrance
    # nodes for the two staircases of one exit), and identical coordinates.
    priority = {"monument": 0, "metro": 1, "fountain": 2, "artwork": 3,
                "police": 4, "bus": 5, "kiosk": 6, "cafe": 7, "bench": 8}
    pois.sort(key=lambda p: (priority.get(p["kind"], 9), p["name"]))
    pois.sort(key=lambda p: (priority.get(p["kind"], 9), p["_d"]))
    kept = []
    for p in pois:
        dup = False
        for q in kept:
            same_place = math.hypot(q["x"] - p["x"], q["z"] - p["z"]) < 15
            same_name = bool(p["name"]) and p["name"] == q["name"]
            if same_place and (same_name or q["kind"] == p["kind"]):
                dup = True
                break
        if dup:
            continue
        kept.append(p)

    # hard cap on street furniture so the 3D scene stays readable
    out = []
    for kind, cap in (("monument", 40), ("metro", 40), ("fountain", 30),
                      ("artwork", 30), ("police", 10), ("bus", 40),
                      ("kiosk", 40), ("cafe", 160), ("bench", 120)):
        n = 0
        for p in kept:
            if p["kind"] != kind:
                continue
            if n >= cap:
                continue
            n += 1
            out.append(p)
    out.sort(key=lambda p: (priority.get(p["kind"], 9), p["_d"]))
    out = [{"id": "", "kind": p["kind"], "name": p["name"],
            "x": round(p["x"], 1), "z": round(p["z"], 1), "yaw": 0} for p in out]
    for i, p in enumerate(out, 1):
        p["id"] = f"osm-{p['kind']}-{i:03d}"

    with open(OUT, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    meta = {
        "source": "OpenStreetMap via Overpass API (maps.mail.ru mirror), tile-wise",
        "endpoint": "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        "license": "ODbL 1.0 — © OpenStreetMap contributors",
        "attribution": "© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)",
        "coordinateSystem": "CONTRACT §2.1: x=(lon-2.3633)*73100 (east), z=(48.8675-lat)*110540 (south), metres",
        "boundsKept": {"xmin": XMIN, "xmax": XMAX, "zmin": ZMIN, "zmax": ZMAX},
        "rawResponsesUsed": used,
        "rawResponsesSkipped": bad,
        "elementCountBeforeDedupe": len(pois),
        "counts": dict(Counter(p["kind"] for p in out)),
        "metroStationsNamedWith": "BD TOPO V3 equipement_de_transport (Station de métro)",
        "dedupe": "same kind+name within 15 m collapsed; caps: cafe 160, bench 120, others ≤40",
        "notable": "Miroir d'Eau (OSM amenity=fountain) is the real water feature on the square at (-11.5, -45.8); "
                   "the demo layout's invented fountain at (-30, 0) has no OSM counterpart.",
        "knownGaps": [
            "No 报刊亭 (kiosk) found in the fetched tiles unless OSM tags them shop=kiosk/newsagent.",
            "OSM POIs exist only where OSM mappers added them; not every café/bench is present.",
            "Metro points are railway=subway_entrance nodes (street-level stairs), not station platforms.",
        ],
    }
    with open(OUT_META, "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"wrote {OUT}: {len(out)} pois {meta['counts']}")
    print(f"wrote {OUT_META}")
    print(f"raw files used: {used}")
    if bad:
        print(f"raw files skipped (errors/empty): {bad}")


if __name__ == "__main__":
    main()
