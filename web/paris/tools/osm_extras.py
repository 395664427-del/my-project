#!/usr/bin/env python3
"""Emit `roads.extra.json` and `metro_entrances.json` for blender-city.

roads.extra.json  — every BD TOPO `troncon_de_route` segment with the fields the
  3D pass needs for markings / street furniture:
    id, kind (primary|secondary|tertiary|residential|service|pedestrian),
    lanes (BD TOPO nombre_de_voies), nature (raw BD TOPO nature), importance,
    width (m, carriageway + sidewalks), name, line [[x,z],...], oneway, contractKind.
  Mapping: importance 3→primary, 4→secondary, 5→tertiary, 6→residential;
  nature Sentier/Escalier or accès véhicule impossible→pedestrian;
  prive=True→service. contractKind folds tertiary into residential so the file also
  fits CONTRACT §2.3's enum.

metro_entrances.json — OSM `railway=subway_entrance` nodes with station name, exit
  ref, street, x/z and yaw. yaw = direction of the nearest road segment
  (0 = north/-Z, 90 = east/+X, 180 = south/+Z, 270 = west/-X); null when no road
  is within 60 m.

Usage: python3 tools/osm_extras.py
"""
import glob
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PARIS = os.path.dirname(HERE)
RAW = os.path.join(PARIS, "data", "osm", "raw")
CITY = os.path.join(PARIS, "data", "osm", "city.bdtopo.json")
OUT_ROADS = os.path.join(PARIS, "data", "osm", "roads.extra.json")
OUT_METRO = os.path.join(PARIS, "data", "osm", "metro_entrances.json")

LAT0, LON0 = 48.8675, 2.3633
MX_LON, MX_LAT = 73100.0, 110540.0
SQ = (50.6, 2.2)   # real square centre (from city.bdtopo.json stats)


def xy(lon, lat):
    return ((lon - LON0) * MX_LON, (LAT0 - lat) * MX_LAT)


def raw_roads():
    """id-keyed lookup of raw BD TOPO attributes, joined to city roads by geometry."""
    d = json.load(open(os.path.join(RAW, "bdtopo_troncon_de_route.geojson")))
    out = []
    for f in d.get("features", []):
        p = f["properties"]
        g = f["geometry"]
        lines = [g["coordinates"]] if g["type"] == "LineString" else g.get("coordinates", [])
        pts = []
        for line in lines:
            pts.extend([xy(c[0], c[1]) for c in line if len(c) >= 2])
        if not pts:
            continue
        out.append({
            "cleabs": p.get("cleabs"),
            "nature": p.get("nature") or "",
            "importance": p.get("importance"),
            "lanes": p.get("nombre_de_voies"),
            "largeur": p.get("largeur_de_chaussee"),
            "acces_vl": p.get("acces_vehicule_leger") or "",
            "acces_pieton": p.get("acces_pieton") or "",
            "prive": p.get("prive"),
            "sens": p.get("sens_de_circulation") or "",
            "name": p.get("nom_voie_ban_droite") or p.get("nom_voie_ban_gauche") or "",
            "pts": pts,
        })
    return out


def classify(raw):
    nature = (raw["nature"] or "").lower()
    acc_vl = raw["acces_vl"]
    try:
        imp = int(raw["importance"] or 6)
    except (TypeError, ValueError):
        imp = 6
    if "sentier" in nature or "escalier" in nature or acc_vl == "Physiquement impossible":
        kind = "pedestrian"
    elif str(raw["prive"]).lower() in ("true", "1") or acc_vl == "Restreint aux ayants droit":
        kind = "service"
    elif imp <= 3:
        kind = "primary"
    elif imp == 4:
        kind = "secondary"
    elif imp == 5:
        kind = "tertiary"
    else:
        kind = "residential"
    contract = "residential" if kind == "tertiary" else (
        "footway" if kind == "pedestrian" and "sentier" in nature else kind)
    return kind, contract


def dist_point_seg(p, a, b):
    ax, az = a
    bx, bz = b
    px, pz = p
    dx, dz = bx - ax, bz - az
    L2 = dx * dx + dz * dz
    if L2 < 1e-9:
        return math.hypot(px - ax, pz - az), (ax, az), (bx, bz)
    t = max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / L2))
    qx, qz = ax + t * dx, az + t * dz
    return math.hypot(px - qx, pz - qz), (ax, az), (bx, bz), dx, dz


def build_roads():
    """Rebuild the road list straight from the BD TOPO raw features, using the
    exact same clip/simplify pipeline as osm_to_city.py, and add the extra
    attributes (lanes / nature / importance / 6-level kind)."""
    import osm_to_city as oc

    # same exact clip window as osm_to_city.build() (meta.worldRect is rounded)
    rect = (-650.0, oc.WORLD_BBOX[1], 650.0, oc.WORLD_BBOX[3])
    d = json.load(open(os.path.join(RAW, "bdtopo_troncon_de_route.geojson")))
    roads = []
    for f in d.get("features", []):
        p = f["properties"]
        g = f["geometry"]
        lines = [g["coordinates"]] if g["type"] == "LineString" else g.get("coordinates", [])
        try:
            imp = int(p.get("importance") or 6)
        except (TypeError, ValueError):
            imp = 6
        try:
            lanes = p.get("nombre_de_voies")
            lanes = int(lanes) if lanes not in (None, "") else None
        except (TypeError, ValueError):
            lanes = None
        nature = p.get("nature") or ""
        acc_vl = p.get("acces_vehicule_leger") or ""
        low = nature.lower()
        prive = str(p.get("prive")).lower() in ("true", "1")
        if "sentier" in low or "escalier" in low or acc_vl == "Physiquement impossible":
            kind = "pedestrian"
        elif prive:
            kind = "service"
        elif imp <= 3:
            kind = "primary"
        elif imp == 4:
            kind = "secondary"
        elif imp == 5:
            kind = "tertiary"
        else:
            kind = "residential"
        contract = "residential" if kind == "tertiary" else kind

        largeur = p.get("largeur_de_chaussee") or 0
        if largeur:
            width = largeur + 4.0
        elif lanes:
            width = lanes * 3.25 + 4.0
        else:
            width = 5.0
        if kind == "pedestrian":
            width = max(8.0, width) if "impossible" in acc_vl else 3.0
        width = max(3.0, min(30.0, width))
        if nature == "Route à 2 chaussées":
            width = max(width, 14.0)

        sens = p.get("sens_de_circulation") or ""
        oneway = True if sens == "Sens direct" else (False if sens in ("Double sens", "Sans objet") else None)
        name = p.get("nom_voie_ban_droite") or p.get("nom_voie_ban_gauche") or ""
        for line in lines:
            pts = oc.line_xy(line)
            if len(pts) < 2:
                continue
            for run in oc.clip_line(pts, rect):
                run = oc.rdp(run, 0.8)
                if len(run) < 2:
                    continue
                if math.hypot(run[0][0] - run[-1][0], run[0][1] - run[-1][1]) < 4:
                    continue
                roads.append({
                    "id": f"r{len(roads) + 1:04d}",
                    "kind": kind,
                    "contractKind": contract,
                    "lanes": lanes,
                    "nature": nature,
                    "importance": imp,
                    "width": round(width, 1),
                    "name": name,
                    "oneway": oneway,
                    "line": [[round(q[0], 2), round(q[1], 2)] for q in run],
                })
    payload = {
        "meta": {
            "source": "IGN BD TOPO V3 — BDTOPO_V3:troncon_de_route (Géoplateforme WFS)",
            "license": "Licence Ouverte 2.0 (Etalab) — © IGN",
            "coordinateSystem": "CONTRACT §2.1: x=(lon-2.3633)*73100 east, z=(48.8675-lat)*110540 south, metres",
            "count": len(roads),
            "kindMapping": {
                "primary": "importance 3",
                "secondary": "importance 4",
                "tertiary": "importance 5",
                "residential": "importance 6",
                "service": "prive=true",
                "pedestrian": "nature=Sentier/Escalier 或 acces_vehicule_leger='Physiquement impossible'",
            },
            "tertiaryNote": "契约 §2.3 的 roads.kind 没有 tertiary；contractKind 已折回 residential，按 kind 用 6 级分类、按 contractKind 用契约枚举。",
            "lanesNote": "lanes = BD TOPO nombre_de_voies（不含人行道），null 表示原始数据缺失。",
            "widthNote": "width = 车行道宽 + 4 m 人行道（缺测时 lanes×3.25+4），步道 3 m，双幅路 ≥14 m。",
        },
        "roads": roads,
    }
    json.dump(payload, open(OUT_ROADS, "w"), ensure_ascii=False)
    from collections import Counter
    print(f"wrote {OUT_ROADS}: {len(roads)} segments, kinds={dict(Counter(r['kind'] for r in roads))}")


def build_metro():
    # OSM entrance nodes, merged across raw tiles
    els = {}
    for fn in (glob.glob(os.path.join(RAW, "osm_*.json"))):
        base = os.path.basename(fn)
        if base.startswith("osm_pois_merged"):
            continue
        try:
            d = json.load(open(fn))
        except Exception:
            continue
        for el in d.get("elements", []):
            els[(el["type"], el["id"])] = el
    stations = []
    bd = os.path.join(RAW, "bdtopo_equipement_de_transport.geojson")
    if os.path.exists(bd):
        d = json.load(open(bd))
        for f in d.get("features", []):
            p = f["properties"]
            if p.get("nature") != "Station de métro":
                continue
            pts = []

            def walk(c):
                if isinstance(c[0], (int, float)):
                    pts.append(c)
                else:
                    for q in c:
                        walk(q)

            walk(f["geometry"]["coordinates"])
            if pts:
                lon = sum(q[0] for q in pts) / len(pts)
                lat = sum(q[1] for q in pts) / len(pts)
                x, z = xy(lon, lat)
                stations.append((x, z, p.get("toponyme") or "Métro"))

    city = json.load(open(CITY))
    road_segs = []
    for r in city["roads"]:
        for i in range(len(r["line"]) - 1):
            road_segs.append((r["line"][i], r["line"][i + 1]))

    out = []
    seen = []
    for el in els.values():
        tags = el.get("tags") or {}
        if tags.get("railway") != "subway_entrance":
            continue
        lon, lat = el.get("lon"), el.get("lat")
        if lon is None:
            continue
        x, z = xy(lon, lat)
        # same exit mapped twice (two nodes for two staircases / duplicate mapping)
        if any(math.hypot(x - s[0], z - s[1]) < 12 for s in seen):
            continue
        near = min(stations, key=lambda s: math.hypot(s[0] - x, s[1] - z), default=None)
        station = near[2] if near and math.hypot(near[0] - x, near[1] - z) < 260 else ""
        # yaw from nearest road segment
        bestd, bestdir = 1e9, None
        for a, b in road_segs:
            dx, dz = b[0] - a[0], b[1] - a[1]
            d = dist_point_seg((x, z), a, b)[0]
            if d < bestd:
                bestd = d
                bestdir = (dx, dz)
        yaw = None
        if bestdir and bestd <= 60 and (abs(bestdir[0]) + abs(bestdir[1])) > 1e-6:
            yaw = round((math.degrees(math.atan2(bestdir[0], -bestdir[1]))) % 360, 1)
        out.append({
            "id": "",
            "station": station or "Métro",
            "ref": tags.get("ref"),
            "street": tags.get("name") or "",
            "x": round(x, 1),
            "z": round(z, 1),
            "yaw": yaw,
            "yawSource": "nearest-road" if yaw is not None else None,
            "nearestRoadWithinM": round(bestd, 1) if bestd < 1e9 else None,
            "osmNodeId": el.get("id"),
        })
        seen.append((x, z))
    out.sort(key=lambda e: (e["station"] != "République", e["ref"] or "99"))
    for i, e in enumerate(out, 1):
        e["id"] = f"metro-{i:03d}"
    payload = {
        "meta": {
            "source": "OpenStreetMap railway=subway_entrance (Overpass), named with BD TOPO V3 stations",
            "license": "ODbL 1.0 — © OpenStreetMap contributors; station names © IGN",
            "coordinateSystem": "CONTRACT §2.1: x east, z south, metres from 48.8675,2.3633",
            "yawConvention": "0 = north (-Z), 90 = east (+X), 180 = south (+Z), 270 = west (-X)",
            "yawMethod": "direction of the nearest road segment within 60 m; null otherwise",
            "count": len(out),
            "republiqueCount": sum(1 for e in out if e["station"] == "République"),
        },
        "entrances": out,
    }
    json.dump(payload, open(OUT_METRO, "w"), ensure_ascii=False)
    print(f"wrote {OUT_METRO}: {len(out)} entrances "
          f"({payload['meta']['republiqueCount']} République)")
    for e in out:
        if e["station"] == "République":
            print(f"   ref {e['ref']:>2s}  ({e['x']:7.1f},{e['z']:7.1f})  yaw={e['yaw']}  {e['street']}")


if __name__ == "__main__":
    build_roads()
    build_metro()
