#!/usr/bin/env python3
"""Convert real Paris data into `data/city.osm.json` for the République demo.

Sources (all fetched 2026-11-03 into `data/osm/raw/`):
  * IGN Géoplateforme WFS, BD TOPO V3 (bâtiments, routes, espaces publics,
    hydrographie, végétation, équipements de transport) — Licence Ouverte 2.0.
  * Ville de Paris open data "les-arbres" (individual street trees) — ODbL.
  * OSM Overpass POIs (métro entrances, fountains, artworks, cafés, benches,
    bus stops, police) — ODbL, fetched tile-wise from the maps.mail.ru mirror.

Schema: `web/paris/docs/CONTRACT.md` §2.3. Coordinates: origin 48.8675 N,
2.3633 E; x = east metres, z = south metres; x = (lon-lon0)*73100,
z = (lat0-lat)*110540.

Usage:
    python3 tools/osm_to_city.py            # writes data/city.osm.json + preview
    python3 tools/osm_to_city.py --extent contract   # x ±650 / z ±525 instead

Nothing here is synthesised: every polygon/line/point comes from a raw server
response. Missing categories are reported, not invented.
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PARIS = os.path.dirname(HERE)
RAW = os.path.join(PARIS, "data", "osm", "raw")
OUT_JSON = os.path.join(PARIS, "data", "city.osm.json")
OUT_MANIFEST = os.path.join(PARIS, "data", "osm", "manifest.json")
OUT_PREVIEW = os.path.join(PARIS, "data", "osm", "preview.png")

LAT0, LON0 = 48.8675, 2.3633
MX_PER_DEG_LON = 73100.0     # contract §2.1
MX_PER_DEG_LAT = 110540.0

# world rectangle in local metres (east, south); default = the task bbox
# 48.8615,2.3570,48.8735,2.3700  ->  x[-459,490] z[-663,664]
# but we fetched and keep a 1300 m E-W strip that also covers the CONTRACT
# extent (±650 x), so the scene ground can be 1300 m wide.
BBOX_PTS = (48.8615, 2.3570, 48.8735, 2.3700)
WORLD_BBOX = (
    (BBOX_PTS[1] - LON0) * MX_PER_DEG_LON,   # xmin
    (LAT0 - BBOX_PTS[2]) * MX_PER_DEG_LAT,   # zmin
    (BBOX_PTS[3] - LON0) * MX_PER_DEG_LON,   # xmax
    (LAT0 - BBOX_PTS[0]) * MX_PER_DEG_LAT,   # zmax
)
WORLD_CONTRACT = (-650.0, -525.0, 650.0, 525.0)

LICENSE = {
    "bdtopo": "Licence Ouverte 2.0 (Etalab) — IGN BD TOPO V3",
    "trees": "ODbL — Ville de Paris, 'Les arbres' (opendata.paris.fr)",
    "osm": "ODbL — © OpenStreetMap contributors",
}


# --------------------------------------------------------------------------
# geometry helpers (pure stdlib)
# --------------------------------------------------------------------------
SHIFT_X = 0.0   # optional world alignment offset (see --shift-x)
SHIFT_Z = 0.0


def xy(lon, lat):
    return ((lon - LON0) * MX_PER_DEG_LON + SHIFT_X,
            (LAT0 - lat) * MX_PER_DEG_LAT + SHIFT_Z)


def parse_rings(geom):
    """Return every polygon (list of rings) of a GeoJSON Polygon/MultiPolygon."""
    t = geom.get("type")
    if t == "Polygon":
        return [geom["coordinates"]]
    if t == "MultiPolygon":
        return list(geom["coordinates"])
    return []


def ring_xy(ring):
    out = []
    for p in ring:
        if len(p) < 2:
            continue
        out.append(xy(p[0], p[1]))
    return dedupe(out)


def dedupe(pts, eps=1e-4):
    out = []
    for p in pts:
        if not out or abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps:
            out.append(p)
    while len(out) > 1 and abs(out[0][0] - out[-1][0]) < eps and abs(out[0][1] - out[-1][1]) < eps:
        out.pop()
    return out


def signed_area(pts):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def perimeter(pts):
    p = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        p += math.hypot(x2 - x1, y2 - y1)
    return p


def rdp(pts, eps):
    """Douglas-Peucker for an open polyline."""
    if len(pts) < 3:
        return pts
    a, b = pts[0], pts[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    den = math.hypot(dx, dy)
    best, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        if den < 1e-9:
            d = math.hypot(px - a[0], py - a[1])
        else:
            d = abs(dy * (px - a[0]) - dx * (py - a[1])) / den
        if d > best:
            best, idx = d, i
    if best > eps:
        left = rdp(pts[:idx + 1], eps)
        right = rdp(pts[idx:], eps)
        return left[:-1] + right
    return [a, b]


def simplify_ring(pts, eps, min_pts=4):
    if len(pts) < min_pts:
        return pts
    closed = pts + [pts[0]]
    out = rdp(closed, eps)
    if len(out) > 1 and out[0] == out[-1]:
        out = out[:-1]
    # a closed ring simplified as an open polyline can collapse; retry coarser
    if len(out) >= 3 and abs(signed_area(out)) > 1.0:
        return out
    return pts[:min_pts] if len(pts) >= min_pts else pts


def clip_polygon(pts, rect):
    """Sutherland-Hodgman clip of a convex-or-concave polygon to a rectangle."""
    xmin, zmin, xmax, zmax = rect

    def clip_edge(poly, inside, intersect):
        out = []
        n = len(poly)
        if n == 0:
            return out
        for i in range(n):
            cur, prev = poly[i], poly[i - 1]
            if inside(cur):
                if not inside(prev):
                    out.append(intersect(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(intersect(prev, cur))
        return out

    def ix(a, b, x):
        t = (x - a[0]) / (b[0] - a[0]) if abs(b[0] - a[0]) > 1e-12 else 0.0
        return (x, a[1] + t * (b[1] - a[1]))

    def iz(a, b, z):
        t = (z - a[1]) / (b[1] - a[1]) if abs(b[1] - a[1]) > 1e-12 else 0.0
        return (a[0] + t * (b[0] - a[0]), z)

    poly = list(pts)
    poly = clip_edge(poly, lambda p: p[0] >= xmin, lambda a, b: ix(a, b, xmin))
    poly = clip_edge(poly, lambda p: p[0] <= xmax, lambda a, b: ix(a, b, xmax))
    poly = clip_edge(poly, lambda p: p[1] >= zmin, lambda a, b: iz(a, b, zmin))
    poly = clip_edge(poly, lambda p: p[1] <= zmax, lambda a, b: iz(a, b, zmax))
    return dedupe(poly)


def clip_line(pts, rect):
    """Liang-Barsky clip of a polyline to a rectangle; returns list of runs."""
    xmin, zmin, xmax, zmax = rect

    def clip_seg(a, b):
        x1, y1 = a
        x2, y2 = b
        dx, dy = x2 - x1, y2 - y1
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, x1 - xmin), (dx, xmax - x1), (-dy, y1 - zmin), (dy, zmax - y1)):
            if abs(p) < 1e-12:
                if q < 0:
                    return None
                continue
            t = q / p
            if p < 0:
                if t > t1:
                    return None
                t0 = max(t0, t)
            else:
                if t < t0:
                    return None
                t1 = min(t1, t)
        return ((x1 + t0 * dx, y1 + t0 * dy), (x1 + t1 * dx, y1 + t1 * dy))

    runs, cur = [], []
    for i in range(len(pts) - 1):
        seg = clip_seg(pts[i], pts[i + 1])
        if seg is None:
            if len(cur) >= 2:
                runs.append(cur)
            cur = []
            continue
        if not cur:
            cur = [seg[0], seg[1]]
        elif math.hypot(cur[-1][0] - seg[0][0], cur[-1][1] - seg[0][1]) < 1e-6:
            cur.append(seg[1])
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = [seg[0], seg[1]]
    if len(cur) >= 2:
        runs.append(cur)
    return runs


def load(name):
    path = os.path.join(RAW, name)
    if not os.path.exists(path):
        print(f"  ! missing raw file {name}")
        return None
    with open(path) as f:
        return json.load(f)


def line_xy(coords):
    return dedupe([xy(c[0], c[1]) for c in coords if len(c) >= 2])


# --------------------------------------------------------------------------
# build the city
# --------------------------------------------------------------------------
def build(extent_mode="bbox"):
    rect = WORLD_BBOX if extent_mode == "bbox" else WORLD_CONTRACT
    # widen the x-range to the fetched 1300 m strip (data exists there and the
    # contract extent is 1300 m wide); z stays the authoritative bbox.
    if extent_mode == "bbox":
        rect = (-650.0, rect[1], 650.0, rect[3])
    # keep the same coverage window when a world alignment shift is applied
    rect = (rect[0] + SHIFT_X, rect[1] + SHIFT_Z, rect[2] + SHIFT_X, rect[3] + SHIFT_Z)
    print(f"world rect: x[{rect[0]:.0f},{rect[2]:.0f}] z[{rect[1]:.0f},{rect[3]:.0f}] "
          f"= {rect[2] - rect[0]:.0f} x {rect[3] - rect[1]:.0f} m")

    stats = {"skipped": {}}
    buildings = []
    roads = []
    areas = []
    pois = []
    trees = []

    # ---------------- buildings (BD TOPO) ----------------
    bd = load("bdtopo_batiment.geojson")
    for f in (bd or {}).get("features", []):
        props = f["properties"]
        if props.get("etat_de_l_objet") not in (None, "En service"):
            continue
        if props.get("construction_legere"):
            continue
        for poly in parse_rings(f["geometry"]):
            ring = ring_xy(poly[0])
            if len(ring) < 3:
                continue
            area_m2 = abs(signed_area(ring))
            if area_m2 < 8:            # kiosks / sheds / stairs
                continue
            clipped = clip_polygon(ring, rect)
            if len(clipped) < 3:
                continue
            clipped = simplify_ring(clipped, 0.45)
            if len(clipped) < 3:
                continue
            area_m2 = abs(signed_area(clipped))
            if area_m2 < 6:
                continue
            if signed_area(clipped) < 0:
                clipped.reverse()

            hauteur = props.get("hauteur")
            levels = props.get("nombre_d_etages") or 0
            if not hauteur:
                hauteur = max(3.0, (levels or 2) * 3.1)
            hauteur = float(hauteur)
            if levels <= 0:
                levels = max(1, int(round(hauteur / 3.1)))
            nature = (props.get("nature") or "").lower()
            usage = (props.get("usage_1") or "")
            year = None
            d = props.get("date_d_apparition") or ""
            if len(d) >= 4 and d[:4].isdigit():
                year = int(d[:4])

            kind = "haussmann"
            if "eglise" in nature or usage == "Religieux":
                kind = "church"
            elif "monument" in nature:
                kind = "public"
            elif usage == "Commercial et services" and hauteur >= 20 and (year or 1900) >= 1960:
                kind = "glass"
            elif hauteur >= 26 or ((year or 1900) >= 1965 and hauteur > 12):
                kind = "modern"
            elif usage in ("Annexe",) and hauteur < 8:
                kind = "public"

            if kind in ("haussmann", "public"):
                roof = min(4.5, max(1.6, hauteur * 0.15))
            elif kind == "church":
                roof = min(9.0, hauteur * 0.25)
            else:
                roof = 0.0
            body = max(3.0, hauteur - roof)
            levels = max(1, int(round(body / 3.1)))

            cx = sum(p[0] for p in clipped) / len(clipped)
            cz = sum(p[1] for p in clipped) / len(clipped)
            dist = math.hypot(cx, cz)
            buildings.append({
                "id": f"b{len(buildings) + 1:04d}",
                "poly": [[round(p[0], 2), round(p[1], 2)] for p in clipped],
                "height": round(body, 1),
                "roof": round(roof, 1),
                "levels": levels,
                "kind": kind,
                "hero": dist <= 250.0,
                "shop": usage == "Commercial et services",
                "_dist": dist,
                "_cx": cx,
                "_cz": cz,
                "_area": area_m2,
            })

    # ---------------- roads (BD TOPO) ----------------
    rd = load("bdtopo_troncon_de_route.geojson")
    for f in (rd or {}).get("features", []):
        props = f["properties"]
        geom = f["geometry"]
        lines = [geom["coordinates"]] if geom["type"] == "LineString" else geom.get("coordinates", [])
        nature = props.get("nature") or ""
        acc_vl = props.get("acces_vehicule_leger") or "Libre"
        acc_p = props.get("acces_pieton") or ""
        try:
            importance = int(props.get("importance") or 6)
        except (TypeError, ValueError):
            importance = 6
        if nature in ("Sentier", "Escalier"):
            kind = "footway"
        elif acc_vl == "Physiquement impossible":
            kind = "pedestrian"
        elif importance == 3:
            kind = "primary"
        elif importance == 4:
            kind = "secondary"
        elif importance == 5:
            kind = "residential"
        else:
            kind = "service"

        largeur = props.get("largeur_de_chaussee") or 0
        try:
            nv = int(props.get("nombre_de_voies") or 0)
        except (TypeError, ValueError):
            nv = 0
        if largeur:
            width = largeur + 4.0
        elif nv:
            width = nv * 3.25 + 4.0
        else:
            width = 5.0
        if kind == "footway":
            width = 3.0
        elif kind == "pedestrian":
            width = max(8.0, width)
        width = max(3.0, min(30.0, width))
        if props.get("nature") == "Route à 2 chaussées":
            width = max(width, 14.0)

        name = props.get("nom_voie_ban_droite") or props.get("nom_voie_ban_gauche") or ""
        for line in lines:
            pts = line_xy(line)
            if len(pts) < 2:
                continue
            for run in clip_line(pts, rect):
                run = rdp(run, 0.8)
                if len(run) < 2:
                    continue
                if math.hypot(run[0][0] - run[-1][0], run[0][1] - run[-1][1]) < 4:
                    continue
                roads.append({
                    "id": f"r{len(roads) + 1:04d}",
                    "kind": kind,
                    "width": round(width, 1),
                    "line": [[round(p[0], 2), round(p[1], 2)] for p in run],
                    "name": name,
                })

    # ---------------- areas ----------------
    za = load("bdtopo_zone_d_activite_ou_d_interet.geojson")
    for f in (za or {}).get("features", []):
        props = f["properties"]
        if props.get("nature") != "Espace public":
            continue
        nd = (props.get("nature_detaillee") or "").lower()
        kind = ("park" if "square" in nd else
                "pavement" if any(k in nd for k in ("esplanade", "terrasse", "promenade")) else
                "plaza")
        for poly in parse_rings(f["geometry"]):
            ring = ring_xy(poly[0])
            if len(ring) < 3 or abs(signed_area(ring)) < 250:
                continue
            clipped = simplify_ring(clip_polygon(ring, rect), 0.8)
            if len(clipped) < 3 or abs(signed_area(clipped)) < 200:
                continue
            if signed_area(clipped) < 0:
                clipped.reverse()
            areas.append({
                "id": f"a{len(areas) + 1:04d}", "kind": kind,
                "poly": [[round(p[0], 2), round(p[1], 2)] for p in clipped],
                "name": props.get("toponyme") or "",
            })

    veg = load("bdtopo_zone_de_vegetation.geojson")
    for f in (veg or {}).get("features", []):
        props = f["properties"]
        if (props.get("nature") or "") != "Bois":
            continue
        for poly in parse_rings(f["geometry"]):
            ring = ring_xy(poly[0])
            if len(ring) < 3 or abs(signed_area(ring)) < 400:
                continue
            clipped = simplify_ring(clip_polygon(ring, rect), 1.0)
            if len(clipped) < 3 or abs(signed_area(clipped)) < 300:
                continue
            if signed_area(clipped) < 0:
                clipped.reverse()
            areas.append({
                "id": f"a{len(areas) + 1:04d}", "kind": "park",
                "poly": [[round(p[0], 2), round(p[1], 2)] for p in clipped],
                "name": "",
            })

    hydro = load("bdtopo_surface_hydrographique.geojson")
    for f in (hydro or {}).get("features", []):
        for poly in parse_rings(f["geometry"]):
            ring = ring_xy(poly[0])
            if len(ring) < 3:
                continue
            clipped = simplify_ring(clip_polygon(ring, rect), 0.8)
            if len(clipped) < 3 or abs(signed_area(clipped)) < 50:
                continue
            if signed_area(clipped) < 0:
                clipped.reverse()
            areas.append({
                "id": f"a{len(areas) + 1:04d}", "kind": "water",
                "poly": [[round(p[0], 2), round(p[1], 2)] for p in clipped],
                "name": (f["properties"].get("cpx_toponyme_de_plan_d_eau") or ""),
            })

    # hero = 250 m around the real Place de la République centre (shift-safe)
    square_center = (0.0, 0.0)
    for a in areas:
        if a["kind"] == "plaza" and "République" in (a["name"] or ""):
            n = len(a["poly"])
            square_center = (sum(p[0] for p in a["poly"]) / n,
                             sum(p[1] for p in a["poly"]) / n)
            break
    for b in buildings:
        b["hero"] = math.hypot(b["_cx"] - square_center[0], b["_cz"] - square_center[1]) <= 250.0
    stats["square_center"] = [round(square_center[0], 1), round(square_center[1], 1)]

    # street furniture (cafés / benches) only near the square: a city-wide dump
    # would add hundreds of markers the demo cannot use. Landmarks are kept whole.
    before = len(pois)
    kept = []
    for p in pois:
        if p["kind"] in ("cafe", "bench") and "_x" in p:
            if math.hypot(p["_x"] - square_center[0], p["_z"] - square_center[1]) > 380:
                continue
        kept.append(p)
    pois = kept
    stats["pois_pruned_far"] = before - len(pois)

    # ---------------- trees (Ville de Paris) ----------------
    ar = load("paris_les-arbres.geojson")
    for f in (ar or {}).get("features", []):
        co = f["geometry"]["coordinates"]
        x, z = xy(co[0], co[1])
        if not (rect[0] <= x <= rect[2] and rect[1] <= z <= rect[3]):
            continue
        p = f["properties"]
        h = p.get("hauteurenm") or 10
        scale = max(0.5, min(1.9, float(h) / 11.0))
        trees.append((x, z, scale, p.get("genre") or "", p.get("espece") or "", h))

    # ---------------- POIs ----------------
    station_points = []
    eq = load("bdtopo_equipement_de_transport.geojson")
    for f in (eq or {}).get("features", []):
        p = f["properties"]
        if p.get("nature") != "Station de métro":
            continue
        for poly in parse_rings(f["geometry"]):
            ring = ring_xy(poly[0])
            if len(ring) < 3:
                continue
            cx = sum(q[0] for q in ring) / len(ring)
            cz = sum(q[1] for q in ring) / len(ring)
            if rect[0] <= cx <= rect[2] and rect[1] <= cz <= rect[3]:
                station_points.append((cx, cz, p.get("toponyme") or "Métro"))

    osm = None
    osm_els = {}
    import glob as _glob
    for _fn in sorted(_glob.glob(os.path.join(RAW, "osm_poi_*.json")) +
                      _glob.glob(os.path.join(RAW, "osm_pois_*.json")) +
                      _glob.glob(os.path.join(RAW, "osm_core_pois*.json"))):
        try:
            _d = json.load(open(_fn))
        except Exception:
            continue
        for _el in _d.get("elements", []):
            osm_els[(_el["type"], _el["id"])] = _el
    if osm_els and not os.environ.get("OSM_POIS"):
        osm_els = {}          # city.bdtopo.json = BD TOPO canonical; OSM POIs -> pois.extra.json
    if osm_els:
        osm = {"elements": list(osm_els.values())}
        stats["osm_elements"] = len(osm_els)
        stats["osm_tile_files"] = len([f for f in _glob.glob(os.path.join(RAW, "osm_poi_*.json"))])
    used_osm_plaza = False
    if osm:
        counts = {}
        for el in osm.get("elements", []):
            tags = el.get("tags") or {}
            kind = None
            if tags.get("railway") == "subway_entrance":
                kind = "metro"
            elif tags.get("amenity") == "fountain":
                kind = "fountain"
            elif tags.get("historic") or tags.get("memorial"):
                kind = "monument"
            elif tags.get("tourism") == "artwork":
                kind = "artwork"
            elif tags.get("amenity") in ("cafe", "restaurant"):
                kind = "cafe"
            elif tags.get("amenity") == "bench":
                kind = "bench"
            elif tags.get("highway") == "bus_stop" or tags.get("amenity") == "bus_station":
                kind = "bus"
            elif tags.get("amenity") == "police":
                kind = "police"
            if not kind:
                continue
            if el["type"] == "node":
                lon, lat = el.get("lon"), el.get("lat")
                if lon is None or lat is None:
                    continue
                x, z = xy(lon, lat)
            else:
                geom = el.get("geometry") or []
                if not geom:
                    continue
                pts = [xy(g["lon"], g["lat"]) for g in geom if "lon" in g]
                if not pts:
                    continue
                x = sum(q[0] for q in pts) / len(pts)
                z = sum(q[1] for q in pts) / len(pts)
            if not (rect[0] <= x <= rect[2] and rect[1] <= z <= rect[3]):
                continue
            name = tags.get("name") or ""
            if kind == "metro":
                ref = tags.get("ref")
                nearest = min(station_points, key=lambda s: math.hypot(s[0] - x, s[1] - z), default=None)
                station = nearest[2] if nearest and math.hypot(nearest[0] - x, nearest[1] - z) < 260 else None
                if station:
                    name = f"{station} · 出口 {ref}" if ref else station
                elif not name:
                    name = "Métro"
            elif not name:
                name = {"cafe": "Café", "bench": "Banc", "bus": "Arrêt de bus",
                        "fountain": "Fontaine", "artwork": "Œuvre d'art",
                        "police": "Commissariat", "monument": "Monument"}.get(kind, kind)
            counts[kind] = counts.get(kind, 0) + 1
            pois.append({"id": f"p{len(pois) + 1:04d}", "kind": kind, "name": name,
                         "x": round(x, 1), "z": round(z, 1), "yaw": 0,
                         "_x": x, "_z": z, "_osm": True})
        stats["osm_poi_counts"] = counts

        # OSM square polygons: optional only (they duplicate BD TOPO areas, which
        # are canonical for this demo).
        for el in (osm.get("elements", []) if os.environ.get("OSM_AREAS") else []):
            if el["type"] == "node":
                continue
            tags = el.get("tags") or {}
            is_plaza = tags.get("place") in ("square", "plaza")
            if not (is_plaza or tags.get("leisure") in ("park", "garden")
                    or tags.get("natural") == "water"):
                continue
            geom = el.get("geometry") or []
            if len(geom) < 4:
                continue
            ring = dedupe([xy(g["lon"], g["lat"]) for g in geom if "lon" in g])
            if len(ring) < 3 or abs(signed_area(ring)) < 800:
                continue
            name = tags.get("name") or ""
            clipped = simplify_ring(clip_polygon(ring, rect), 0.8)
            if len(clipped) < 3 or abs(signed_area(clipped)) < 500:
                continue
            if signed_area(clipped) < 0:
                clipped.reverse()
            kind = "plaza" if is_plaza else ("water" if tags.get("natural") == "water" else "park")
            if name and any(a["name"] == name and a["kind"] == kind for a in areas):
                old = next(a for a in areas if a["name"] == name and a["kind"] == kind)
                if abs(signed_area(clipped)) <= abs(signed_area([tuple(p) for p in old["poly"]])) * 1.08:
                    continue
                areas.remove(old)
            if is_plaza and "République" in name:
                used_osm_plaza = True
            areas.append({
                "id": f"a{len(areas) + 1:04d}", "kind": kind,
                "poly": [[round(p[0], 2), round(p[1], 2)] for p in clipped],
                "name": name,
            })

    # BD TOPO monument footprint = Monument à la République (statue pedestal)
    if bd:
        for f in bd["features"]:
            p = f["properties"]
            if (p.get("nature") or "").lower() != "monument":
                continue
            for poly in parse_rings(f["geometry"]):
                ring = ring_xy(poly[0])
                if len(ring) < 3:
                    continue
                x = sum(q[0] for q in ring) / len(ring)
                z = sum(q[1] for q in ring) / len(ring)
                pois.insert(0, {"id": "p0001", "kind": "monument",
                                "name": "Monument à la République",
                                "x": round(x, 1), "z": round(z, 1), "yaw": 0})
                break
            break
    else:
        pass

    # metro entrances fallback (BD TOPO station footprints) if OSM failed
    if not any(p["kind"] == "metro" for p in pois):
        for cx, cz, nm in station_points:
            pois.append({"id": f"p{len(pois) + 1:04d}", "kind": "metro", "name": nm,
                         "x": round(cx, 1), "z": round(cz, 1), "yaw": 0})

    # dedupe metro exits: same station+ref (or <12 m apart) = one entrance
    seen_metro = []
    deduped = []
    for p in pois:
        if p["kind"] == "metro" and p.get("_osm"):
            key = p["name"].split(" · ")[-1] if " · " in p["name"] else p["name"]
            dup = any(p["name"].split(" · ")[0] == q["name"].split(" · ")[0] and key == (
                q["name"].split(" · ")[-1] if " · " in q["name"] else q["name"])
                for q in seen_metro)
            near = any(math.hypot(p["x"] - q["x"], p["z"] - q["z"]) < 12 for q in seen_metro)
            if dup or near:
                continue
            seen_metro.append(p)
        deduped.append(p)
    pois = deduped

    # renumber pois
    for p in pois:
        p.pop("_x", None)
        p.pop("_z", None)
        p.pop("_osm", None)
    for i, p in enumerate(pois, 1):
        p["id"] = f"p{i:04d}"

    # ---------------- assemble ----------------
    buildings.sort(key=lambda b: (not b["hero"], b["_dist"]))
    for i, b in enumerate(buildings, 1):
        b["id"] = f"b{i:04d}"
        b.pop("_dist", None)
        b.pop("_area", None)
        b.pop("_cx", None)
        b.pop("_cz", None)
    roads.sort(key=lambda r: ({"primary": 0, "secondary": 1, "residential": 2,
                               "service": 3, "pedestrian": 4, "footway": 5}[r["kind"]],
                              r["name"]))
    for i, r in enumerate(roads, 1):
        r["id"] = f"r{i:04d}"

    extent = {"w": round((rect[2] - rect[0]) / 10) * 10,
              "h": round((rect[3] - rect[1]) / 10) * 10}
    city = {
        "meta": {
            "origin": [LAT0, LON0],
            "extent": extent,
            "source": "IGN-BDTOPO-V3+ParisOpenData+OSM",
            "sourceDetail": "IGN Géoplateforme BD TOPO V3 (buildings, roads, public spaces, water, vegetation), "
                            "Ville de Paris open data 'les-arbres', OSM Overpass POIs",
            "license": LICENSE["bdtopo"] + "; trees " + LICENSE["trees"] + "; POIs " + LICENSE["osm"],
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "worldRect": {"xmin": round(rect[0], 1), "zmin": round(rect[1], 1),
                          "xmax": round(rect[2], 1), "zmax": round(rect[3], 1)},
            "worldShift": {"x": SHIFT_X, "z": SHIFT_Z},
        },
        "buildings": buildings,
        "roads": roads,
        "areas": areas,
        "trees": [[round(t[0], 1), round(t[1], 1), round(t[2], 2)] for t in trees],
        "pois": pois,
    }
    stats.update({
        "extent": extent,
        "world_rect": rect,
        "buildings": len(buildings),
        "hero_buildings": sum(1 for b in buildings if b["hero"]),
        "roads": len(roads),
        "road_names": len({r["name"] for r in roads if r["name"]}),
        "areas": len(areas),
        "area_kinds": {k: sum(1 for a in areas if a["kind"] == k) for k in
                       ("plaza", "park", "grass", "water", "pavement")},
        "trees": len(trees),
        "pois": len(pois),
        "poi_kinds": {k: sum(1 for p in pois if p["kind"] == k) for k in
                      sorted({p["kind"] for p in pois})},
        "osm_plaza_used": used_osm_plaza,
        "building_kinds": {k: sum(1 for b in buildings if b["kind"] == k) for k in
                           sorted({b["kind"] for b in buildings})},
        "trees_detail": [
            {"x": round(t[0], 1), "z": round(t[1], 1), "h": t[5],
             "genre": t[3], "espece": t[4]} for t in trees
        ],
    })
    return city, stats


# --------------------------------------------------------------------------
# manifest + preview
# --------------------------------------------------------------------------
def write_manifest(stats, city):
    manifest = {
        "title": "Place de la République, Paris — real city data",
        "generated": city["meta"]["generated"],
        "origin": {"lat": LAT0, "lon": LON0},
        "extent_m": city["meta"]["extent"],
        "world_rect_m": {"xmin": round(stats["world_rect"][0], 1),
                         "zmin": round(stats["world_rect"][1], 1),
                         "xmax": round(stats["world_rect"][2], 1),
                         "zmax": round(stats["world_rect"][3], 1)},
        "requested_bbox": {"south": 48.8615, "west": 2.3570, "north": 48.8735, "east": 2.3700},
        "fetch_bbox": {"south": 48.8615, "west": 2.3544, "north": 48.8735, "east": 2.3722},
        "sources": [
            {"name": "IGN BD TOPO V3", "endpoint": "https://data.geopf.fr/wfs/ows",
             "layers": ["batiment", "troncon_de_route", "voie_nommee",
                        "zone_d_activite_ou_d_interet", "zone_de_vegetation",
                        "surface_hydrographique", "equipement_de_transport"],
             "license": LICENSE["bdtopo"],
             "attribution": "© IGN — BD TOPO® V3, Licence Ouverte 2.0 (Etalab)"},
            {"name": "Ville de Paris — Les arbres", "endpoint": "https://opendata.paris.fr",
             "dataset": "les-arbres", "license": LICENSE["trees"],
             "attribution": "© Ville de Paris — Les arbres (ODbL)"},
            {"name": "OpenStreetMap POIs (Overpass, tile-wise)",
             "endpoint": "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
             "license": LICENSE["osm"],
             "attribution": "© OpenStreetMap contributors, ODbL 1.0"},
        ],
        "counts": {k: stats[k] for k in
                   ("buildings", "hero_buildings", "roads", "road_names", "areas",
                    "area_kinds", "trees", "pois", "poi_kinds", "building_kinds")},
        "world_shift_m": {"x": SHIFT_X, "z": SHIFT_Z},
        "notes": [
            ("World XZ shift %.1f/%.1f m applied so the real Monument à la République "
             "sits on the demo layout marker (-30, 0). Geometry is otherwise untouched."
             % (SHIFT_X, SHIFT_Z)) if (SHIFT_X or SHIFT_Z) else "No world shift: coordinates "
            "follow CONTRACT 2.1 exactly (x=(lon-2.3633)*73100, z=(48.8675-lat)*110540).",
            "Buildings/roads/public spaces are real IGN BD TOPO V3 vectors, not procedural.",
            "Building height = BD TOPO 'hauteur' (ground to roof top). 'height' in city.osm.json "
            "is the body up to the cornice, 'roof' is the mansard/pitched part, so height+roof "
            "reproduces the measured total.",
            "levels = BD TOPO nombre_d_etages when present, else round(height/3.1).",
            "Trees are individual street trees from the Ville de Paris inventory "
            "(3860 within 950 m; only those inside the world rect are emitted).",
            "Metro POIs are OSM railway=subway_entrance nodes; names use the exit ref and "
            "the nearest BD TOPO station. If OSM failed, BD TOPO station footprints are used.",
            "Missing (not invented): café/kiosk/bench/bus/police POIs only where OSM had them; "
            "no façade textures, no traffic signs, no building materials.",
            "The demo bbox in CONTRACT §2.1 (1300 x 1050 m) does not match the requested "
            "bbox 48.8615,2.3570,48.8735,2.3700, which is 950 m E-W x 1327 m N-S. This build "
            "keeps the full bbox N-S and extends E-W to 1300 m so both readings are covered.",
        ],
        "trees_detail": {
            "note": "species/height per tree, same order as city.osm.json.trees",
            "items": stats["trees_detail"],
        },
    }
    with open(OUT_MANIFEST, "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"manifest -> {OUT_MANIFEST}")


def draw_preview(city, out_path=None):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon as MPoly
    except Exception as e:  # pragma: no cover
        print(f"preview skipped (matplotlib unavailable: {e})")
        return
    rect = city["meta"]["worldRect"]
    fig, ax = plt.subplots(figsize=(13, 13), dpi=150)
    ax.set_facecolor("#F1F3F5")
    colors = {"plaza": "#E5DCCB", "park": "#CFE0BF", "grass": "#CFE0BF",
              "water": "#A9C7DF", "pavement": "#E9E4DA"}
    for a in city["areas"]:
        ax.add_patch(MPoly(a["poly"], closed=True, facecolor=colors.get(a["kind"], "#EEE"),
                           edgecolor="none", zorder=1))
    for r in city["roads"]:
        lw = max(0.35, r["width"] * 0.085)
        col = {"primary": "#8E9298", "secondary": "#9BA0A6", "residential": "#A8ADB3",
               "service": "#B4B9BF", "pedestrian": "#C3C7CC", "footway": "#CFD3D7"}[r["kind"]]
        xs = [p[0] for p in r["line"]]
        zs = [p[1] for p in r["line"]]
        ax.plot(xs, zs, color=col, lw=lw, solid_capstyle="round", zorder=2)
    for b in city["buildings"]:
        h = b["height"] + b["roof"]
        shade = 0.62 + min(0.3, h / 120.0)
        ax.add_patch(MPoly(b["poly"], closed=True,
                           facecolor=(shade * 0.96, shade * 0.93, shade * 0.88),
                           edgecolor="#6B6459", lw=0.25, zorder=3))
    if city["trees"]:
        ax.scatter([t[0] for t in city["trees"]], [t[1] for t in city["trees"]],
                   s=3.5, c="#4F7A3D", alpha=0.85, zorder=4, linewidths=0)
    marker = {"monument": ("*", "#B8860B", 150), "fountain": ("o", "#2E7CF6", 30),
              "metro": ("s", "#0A59F7", 34), "artwork": ("^", "#7326FF", 26),
              "police": ("P", "#E84026", 40), "bus": ("h", "#ED6F21", 26),
              "cafe": (".", "#8A6D3B", 12), "bench": (".", "#7A7A7A", 8)}
    seen = set()
    for p in city["pois"]:
        m, c, s = marker.get(p["kind"], ("o", "#999999", 10))
        label = None
        if p["kind"] in ("monument", "metro") and p["kind"] not in seen:
            label = {"monument": "Monument", "metro": "Métro"}[p["kind"]]
            seen.add(p["kind"])
        ax.scatter(p["x"], p["z"], marker=m, c=c, s=s, zorder=6,
                   edgecolors="white", linewidths=0.4, label=label)
    # demo cameras from layout.json, to prove the real data lines up with them
    layout_path = os.path.join(PARIS, "data", "layout.json")
    if os.path.exists(layout_path):
        try:
            layout = json.load(open(layout_path))
            for cam in layout.get("cameras", []):
                x, z = cam["pos"][0], cam["pos"][2]
                ax.scatter([x], [z], marker="v", c="#E84026", s=40, zorder=7,
                           edgecolors="white", linewidths=0.5)
                ax.annotate(cam["id"].upper(), (x, z), textcoords="offset points",
                            xytext=(4, 4), fontsize=5.5, color="#8A2A16", zorder=8)
        except Exception as e:
            print(f"  camera overlay skipped: {e}")
    ax.scatter([0], [0], marker="+", c="#111111", s=260, linewidths=1.4, zorder=9)
    ax.annotate("origin 48.8675, 2.3633", (0, 0), textcoords="offset points",
                xytext=(8, -12), fontsize=7, color="#111111", zorder=9)
    ax.set_xlim(rect["xmin"], rect["xmax"])
    ax.set_ylim(rect["zmax"], rect["zmin"])   # z = south, so north is up
    ax.set_aspect("equal")
    ax.set_xlabel("x (m, east)")
    ax.set_ylabel("z (m, south)")
    ax.set_title("Place de la République · real data preview\n"
                 f"IGN BD TOPO V3 + Ville de Paris trees + OSM POIs — "
                 f"{len(city['buildings'])} buildings, {len(city['roads'])} road segments, "
                 f"{len(city['areas'])} areas, {len(city['trees'])} trees, "
                 f"{len(city['pois'])} POIs", fontsize=9)
    ax.grid(True, color="white", lw=0.6, alpha=0.9)
    ax.legend(loc="lower left", fontsize=7, frameon=True)
    ax.text(0.99, 0.01, "SIMULATION base · ODbL/Licence Ouverte", transform=ax.transAxes,
            ha="right", fontsize=6, color="#666666")
    # real plaza polygon from layout.json (BD TOPO place polygon used by the demo)
    try:
        layout = json.load(open(os.path.join(PARIS, "data", "layout.json")))
        meta = layout.get("meta") or {}
        poly = meta.get("plazaPoly")
        if poly:
            ax.add_patch(MPoly([[p[0], p[1]] for p in poly], closed=True, fill=False,
                               edgecolor="#0A59F7", lw=1.4, ls="--", zorder=8,
                               label="layout.meta.plazaPoly"))
        mon = meta.get("monument")
        if mon:
            ax.scatter([mon["x"]], [mon["z"]], marker="*", c="#B8860B", s=260,
                       edgecolors="white", linewidths=0.6, zorder=9, label="layout monument")
            ax.annotate(f"Monument ({mon['x']:.1f}, {mon['z']:.1f})", (mon["x"], mon["z"]),
                        textcoords="offset points", xytext=(6, -12), fontsize=6.5,
                        color="#7A5A00", zorder=9)
    except Exception as e:
        print(f"  layout overlay skipped: {e}")
    fig.tight_layout()
    out = out_path or OUT_PREVIEW
    fig.savefig(out)
    print(f"preview -> {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--extent", choices=["bbox", "contract"], default="bbox")
    ap.add_argument("--out", default=None, help="city json output path")
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--preview-only", default=None,
                    help="skip building; redraw preview from an existing city json")
    ap.add_argument("--shift-x", type=float, default=0.0,
                    help="global x offset in metres (e.g. -68.6 to put the real "
                         "monument, +38.6 m, under the demo marker at -30)")
    ap.add_argument("--shift-z", type=float, default=0.0, help="global z offset in metres")
    args = ap.parse_args()
    global OUT_JSON, OUT_MANIFEST, OUT_PREVIEW, SHIFT_X, SHIFT_Z
    SHIFT_X, SHIFT_Z = args.shift_x, args.shift_z
    if args.out:
        OUT_JSON = args.out
    stem = os.path.splitext(os.path.basename(args.out or OUT_JSON))[0]
    OUT_MANIFEST = os.path.join(HERE, "..", "data", "osm", stem + ".manifest.json")
    OUT_PREVIEW = os.path.join(HERE, "..", "data", "osm", stem + ".preview.png")
    if args.preview_only:
        city = json.load(open(args.preview_only))
        OUT_PREVIEW = os.path.join(HERE, "..", "data", "osm", "preview.png")
        draw_preview(city, OUT_PREVIEW)
        return
    city, stats = build(args.extent)
    with open(OUT_JSON, "w") as f:
        json.dump(city, f, ensure_ascii=False, separators=(",", ":"))
    print(f"city -> {OUT_JSON} ({os.path.getsize(OUT_JSON) // 1024} KB)")
    print(json.dumps({k: v for k, v in stats.items() if k != "trees_detail"},
                     ensure_ascii=False, indent=1))
    write_manifest(stats, city)
    if not args.no_preview:
        draw_preview(city)


if __name__ == "__main__":
    main()
