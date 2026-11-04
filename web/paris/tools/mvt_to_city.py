#!/usr/bin/env python3
"""Build city.osm.json from OpenFreeMap z14 vector tiles (OpenStreetMap data, ODbL).

The z14 building layer is block-level geometry (merged footprints), which is ideal
for Paris blocks: we keep the real block shape and ring it with Haussmann parcels.
Roads/POIs/landuse come from the same tiles.

Usage: /tmp/mvtvenv/bin/python tools/mvt_to_city.py
"""
import json, math, os, random, sys
from pathlib import Path
import mapbox_vector_tile
from shapely.geometry import Polygon, MultiPolygon, LineString, Point, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
TILES = ROOT / "data" / "osm" / "mvt"
OUT = ROOT / "data" / "city.osm.json"
Z = 14
EXT = 4096
TILE_XY = [(8298, 5635), (8299, 5635), (8298, 5636), (8299, 5636)]
LON0, LAT0 = 2.3633, 48.8675
SHIFT_X = -68.0  # put the real monument at the demo's (-30, 0)
SQUARE = Polygon([[-160, -72], [120, -72], [120, 72], [-160, 72]])
random.seed(20261017)

def local(px, py, tx, ty):
    """MVT tile coords (y down after decode? decoder gives bottom-left) -> local meters."""
    n = 2 ** Z
    py = EXT - py  # decoder returns bottom-left origin; flip to y-down
    lon = (tx + px / EXT) / n * 360 - 180
    wy = (ty + py / EXT) / n
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * wy))))
    return ((lon - LON0) * 73100 + SHIFT_X, (LAT0 - lat) * 110540)

def iter_polys(geom):
    if geom["type"] == "Polygon":
        yield geom["coordinates"]
    elif geom["type"] == "MultiPolygon":
        for p in geom["coordinates"]:
            yield p

def iter_lines(geom):
    if geom["type"] == "LineString":
        yield geom["coordinates"]
    elif geom["type"] == "MultiLineString":
        for l in geom["coordinates"]:
            yield l

def area(poly):
    s = 0.0
    for i in range(len(poly)):
        x1, z1 = poly[i]; x2, z2 = poly[(i + 1) % len(poly)]
        s += x1 * z2 - x2 * z1
    return abs(s) / 2

def ring_block(poly_coords, hero, out, rng):
    """Ring a real block polygon with building parcels (5m setback, 16m deep)."""
    shell = poly_coords[0]
    p = Polygon(shell)
    if not p.is_valid or p.area < 250:
        return
    inner = p.buffer(-5.0, join_style=2)
    if inner.is_empty:
        return
    if inner.geom_type == "MultiPolygon":
        inner = max(inner.geoms, key=lambda g: g.area)
    if inner.geom_type != "Polygon":
        return
    ext = list(inner.exterior.coords)[:-1]
    n = len(ext)
    for i in range(n):
        x1, z1 = ext[i]; x2, z2 = ext[(i + 1) % n]
        ex, ez = x2 - x1, z2 - z1
        L = math.hypot(ex, ez)
        if L < 6:
            continue
        ux, uz = ex / L, ez / L
        area2 = sum(ext[k][0] * ext[(k + 1) % n][1] - ext[(k + 1) % n][0] * ext[k][1] for k in range(n))
        if area2 > 0:
            nx, nz = -uz, ux
        else:
            nx, nz = uz, -ux
        pos = 0.0
        while pos < L - 5:
            w = rng.choice((10, 12, 14, 16, 18)) if hero else rng.choice((18, 22, 26, 30))
            w = min(w, L - pos)
            if w < 7:
                break
            gap = 0.35
            if w - gap < 5:
                break
            ax, az = x1 + ux * (pos + gap / 2), z1 + uz * (pos + gap / 2)
            bx, bz = x1 + ux * (pos + w - gap / 2), z1 + uz * (pos + w - gap / 2)
            d = 16.0 if hero else 18.0
            d *= rng.uniform(0.85, 1.10)
            bp = [[ax, az], [bx, bz], [bx + nx * d, bz + nz * d], [ax + nx * d, az + nz * d]]
            bpoly = Polygon(bp)
            if bpoly.is_valid and bpoly.area > 30 and bpoly.intersection(SQUARE).area < 3:
                lv = rng.choices((5, 6, 6, 6, 7), weights=(1, 4, 5, 3, 2))[0]
                out.append({
                    "poly": [[round(x, 1), round(z, 1)] for x, z in bp],
                    "levels": lv, "height": round(lv * 3.05 + 0.6, 2),
                    "roof": 4.4 if lv >= 5 else 3.2,
                    "kind": "haussmann", "hero": bool(hero), "shop": True,
                })
            pos += w

def main():
    rng = random.Random(20261017)
    feats = {"building": [], "transportation": [], "transportation_name": [],
             "landuse": [], "park": [], "water": [], "poi": [], "place": []}
    for tx, ty in TILE_XY:
        f = TILES / f"tile_{tx}_{ty}.pbf"
        if not f.exists():
            print("missing", f); continue
        d = mapbox_vector_tile.decode(f.read_bytes())
        for layer in feats:
            if layer in d:
                feats[layer].extend(d[layer]["features"])
        print("decoded", f.name, {k: len(d.get(k, {}).get("features", [])) for k in feats if k in d}, flush=True)

    # Tile-specific conversion: decode per tile (metadata lost after merge).
    buildings = []
    blocks = 0
    for tx, ty in TILE_XY:
        d = mapbox_vector_tile.decode((TILES / f"tile_{tx}_{ty}.pbf").read_bytes())
        for f in d.get("building", {}).get("features", []):
            for poly in iter_polys(f["geometry"]):
                pts = [local(x, y, tx, ty) for x, y in poly[0]]
                p = Polygon(pts)
                if not p.is_valid or p.area < 15:
                    continue
                c = p.centroid
                if abs(c.x) > 700 or abs(c.y) > 560:
                    continue
                if p.intersection(SQUARE).area > 40:
                    continue
                hero = math.hypot(c.x, c.y) < 340
                if p.area > 1400 and math.hypot(c.x, c.y) < 520:
                    ring_block(poly, hero, buildings, rng)
                    blocks += 1
                elif p.area > 260:
                    lv = rng.choices((5, 6, 6, 6, 7), weights=(1, 4, 5, 3, 2))[0]
                    holes = []
                    for ring in poly[1:]:
                        hp = [local(x, y, tx, ty) for x, y in ring]
                        if len(hp) >= 3:
                            holes.append([[round(x, 1), round(z, 1)] for x, z in hp])
                    rec = {
                        "poly": [[round(x, 1), round(z, 1)] for x, z in pts],
                        "levels": lv, "height": round(lv * 3.05 + 0.6, 2),
                        "roof": 4.4 if lv >= 5 else 3.2,
                        "kind": "haussmann", "hero": bool(hero), "shop": True,
                    }
                    if holes:
                        rec["holes"] = holes
                    buildings.append(rec)
                elif p.area > 22:
                    lv = rng.choices((3, 4, 5, 6, 6), weights=(1, 2, 3, 5, 3))[0]
                    buildings.append({
                        "poly": [[round(x, 1), round(z, 1)] for x, z in pts],
                        "levels": lv, "height": round(lv * 3.05 + 0.6, 2),
                        "roof": 4.2 if lv >= 5 else 2.8,
                        "kind": "haussmann", "hero": bool(hero), "shop": True,
                    })
    print("blocks", blocks, "buildings", len(buildings), flush=True)

    # roads from transportation_name centerlines
    roads = []
    seen = set()
    WIDTH = {"motorway": 26, "trunk": 26, "primary": 24, "secondary": 20, "tertiary": 16,
             "minor": 12, "service": 8, "path": 4, "pedestrian": 6, "footway": 3,
             "track": 4, "rail": 0}
    for tx, ty in TILE_XY:
        d = mapbox_vector_tile.decode((TILES / f"tile_{tx}_{ty}.pbf").read_bytes())
        for f in d.get("transportation_name", {}).get("features", []):
            pr = f.get("properties", {})
            cls = pr.get("class") or "minor"
            w = WIDTH.get(cls, 8)
            if w == 0:
                continue
            for line in iter_lines(f["geometry"]):
                pts = [local(x, y, tx, ty) for x, y in line]
                if not any(abs(x) < 680 and abs(z) < 540 for x, z in pts):
                    continue
                # clip to district
                pts = [(round(x, 1), round(z, 1)) for x, z in pts if abs(x) < 690 and abs(z) < 550]
                if len(pts) < 2:
                    continue
                key = (pr.get("name") or "", cls, tuple(pts[:2]), tuple(pts[-2:]))
                if key in seen:
                    continue
                seen.add(key)
                roads.append({"id": f"r{len(roads):03d}", "kind": "primary" if w >= 20 else ("secondary" if w >= 12 else "residential"),
                              "width": w, "line": [[x, z] for x, z in pts], "name": pr.get("name") or ""})
    print("roads", len(roads), flush=True)

    # areas: real landuse/park/water + authored plaza
    areas = [{"id": "a000", "kind": "plaza", "name": "Place de la République",
              "poly": [[round(x, 1), round(z, 1)] for x, z in list(SQUARE.exterior.coords)[:-1]]}]
    for tx, ty in TILE_XY:
        d = mapbox_vector_tile.decode((TILES / f"tile_{tx}_{ty}.pbf").read_bytes())
        for layer, kind in (("park", "grass"), ("water", "water")):
            for f in d.get(layer, {}).get("features", []):
                for poly in iter_polys(f["geometry"]):
                    pts = [local(x, y, tx, ty) for x, y in poly[0]]
                    p = Polygon(pts)
                    if p.area < 400:
                        continue
                    c = p.centroid
                    if abs(c.x) > 680 or abs(c.y) > 540:
                        continue
                    if p.intersection(SQUARE).area > p.area * 0.5:
                        continue
                    areas.append({"id": f"a{len(areas):03d}", "kind": kind,
                                  "name": f.get("properties", {}).get("name") or "",
                                  "poly": [[round(x, 1), round(z, 1)] for x, z in pts]})
        for f in d.get("landuse", {}).get("features", []):
            cls = f.get("properties", {}).get("class")
            if cls not in ("grass", "park", "pitch", "playground", "garden", "cemetery"):
                continue
            for poly in iter_polys(f["geometry"]):
                pts = [local(x, y, tx, ty) for x, y in poly[0]]
                p = Polygon(pts)
                if p.area < 300: continue
                c = p.centroid
                if abs(c.x) > 680 or abs(c.y) > 540: continue
                if p.intersection(SQUARE).area > p.area * 0.5: continue
                areas.append({"id": f"a{len(areas):03d}", "kind": "grass",
                              "name": f.get("properties", {}).get("name") or "",
                              "poly": [[round(x, 1), round(z, 1)] for x, z in pts]})
    print("areas", len(areas), flush=True)

    # trees along roads
    trees = []
    for r in roads:
        if r["width"] < 18: continue
        off = r["width"] / 2 + 5.0
        line = r["line"]
        for i in range(len(line) - 1):
            x1, z1 = line[i]; x2, z2 = line[i + 1]
            L = math.hypot(x2 - x1, z2 - z1)
            if L < 2: continue
            ux, uz = (x2 - x1) / L, (z2 - z1) / L
            nx, nz = -uz, ux
            t = 6
            while t < L:
                for s in (-1, 1):
                    x = x1 + ux * t + nx * off * s
                    z = z1 + uz * t + nz * off * s
                    if abs(x) < 660 and abs(z) < 520 and not SQUARE.contains(Point(x, z)):
                        trees.append([round(x, 1), round(z, 1), round(rng.uniform(0.85, 1.2), 2)])
                t += 42
    # square perimeter trees
    for z in (-64, 64):
        for x in range(-145, 112, 16):
            if abs(x + 30) > 30:
                trees.append([x, z + rng.uniform(-1.2, 1.2), round(rng.uniform(0.9, 1.15), 2)])
    # de-dup
    seen_t = set(); tp = []
    for x, z, s in trees:
        k = (round(x / 4), round(z / 4))
        if k in seen_t: continue
        seen_t.add(k); tp.append([x, z, s])
    print("trees", len(tp), flush=True)

    # POIs
    POI_CLASSES = {"monument", "memorial", "attraction", "artwork", "railway", "subway",
                   "cafe", "restaurant", "bar", "bus", "police", "hospital", "theatre",
                   "museum", "place", "square", "townhall"}
    pois = []
    for tx, ty in TILE_XY:
        d = mapbox_vector_tile.decode((TILES / f"tile_{tx}_{ty}.pbf").read_bytes())
        for f in d.get("poi", {}).get("features", []):
            pr = f.get("properties", {})
            cls = pr.get("class"); name = pr.get("name") or ""
            if cls not in POI_CLASSES and not name: continue
            x, y = f["geometry"]["coordinates"][:2]
            x, z = local(x, y, tx, ty)
            if abs(x) > 460 or abs(z) > 360: continue
            if cls in ("cafe", "restaurant", "bar", "bus") and not name: continue
            pois.append({"id": f"poi{len(pois):03d}", "kind": cls or "poi", "name": name,
                         "x": round(x, 1), "z": round(z, 1), "yaw": 0})
    # dedupe by name+rounded pos
    pp = {}; 
    for p in pois:
        k = (p["name"], round(p["x"] / 8), round(p["z"] / 8))
        pp[k] = p
    pois = list(pp.values())
    print("pois", len(pois), flush=True)

    data = {
        "meta": {
            "name": "Place de la République · Paris (OpenStreetMap via OpenFreeMap z14)",
            "origin": [48.8675, 2.3633],
            "extent": {"w": 1300, "h": 1050},
            "source": "OpenStreetMap / OpenFreeMap vector tiles 20240701",
            "license": "ODbL 1.0 · © OpenStreetMap contributors",
            "buildings": len(buildings), "blocks": blocks, "roads": len(roads),
            "trees": len(tp), "pois": len(pois),
            "note": "Real block shapes + roads + POIs; parcels are procedural Haussmann infill. Monument shifted to (-30,0)."
        },
        "buildings": buildings, "roads": roads, "areas": areas,
        "trees": tp, "pois": pois,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print("wrote", OUT, OUT.stat().st_size // 1024, "KB")

if __name__ == "__main__":
    main()
