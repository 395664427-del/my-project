#!/usr/bin/env python3
"""Generate a Paris-like district (procedural fallback) for the République demo.

Output: web/paris/data/city.json (schema in docs/CONTRACT.md §2.3)
Real OSM footprints, when available, should replace this via tools/osm_to_city.py.
"""
from __future__ import annotations
import json, math, random, sys
from pathlib import Path
from shapely.geometry import Polygon, LineString, Point, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "city.json"
random.seed(20261017)

# ---------------------------------------------------------------- geometry helpers
def chamfer_rect(x0, z0, x1, z1, c=0.0):
    if c <= 0:
        return [[x0, z0], [x1, z0], [x1, z1], [x0, z1]]
    return [[x0 + c, z0], [x1 - c, z0], [x1, z0 + c], [x1, z1 - c],
            [x1 - c, z1], [x0 + c, z1], [x0, z1 - c], [x0, z0 + c]]

def rect_poly(cx, cz, w, d, angle=0.0):
    ca, sa = math.cos(angle), math.sin(angle)
    pts = []
    for dx, dz in ((-w/2, -d/2), (w/2, -d/2), (w/2, d/2), (-w/2, d/2)):
        pts.append([cx + dx*ca - dz*sa, cz + dx*sa + dz*ca])
    return pts

def poly_area(p):
    s = 0.0
    for i in range(len(p)):
        x1, z1 = p[i]; x2, z2 = p[(i+1) % len(p)]
        s += x1*z2 - x2*z1
    return abs(s) * 0.5

def centroid(p):
    s = 0.0; cx = 0.0; cz = 0.0
    for i in range(len(p)):
        x1, z1 = p[i]; x2, z2 = p[(i+1) % len(p)]
        cr = x1*z2 - x2*z1
        s += cr; cx += (x1+x2)*cr; cz += (z1+z2)*cr
    s *= 0.5
    if abs(s) < 1e-9:
        return sum(x for x, _ in p)/len(p), sum(z for _, z in p)/len(p)
    return cx/(6*s), cz/(6*s)

def line_buf(line, width):
    return LineString([(x, z) for x, z in line]).buffer(width/2, cap_style=2, join_style=2)

# ---------------------------------------------------------------- scene constants
SQUARE = Polygon(chamfer_rect(-160, -72, 120, 72, 14))
SQUARE_OUT = SQUARE.buffer(2)

PRIMARY = [
    # name, kind, width, points
    ("Boulevard du Temple", "primary", 26, [(-700, -84), (700, -84)]),
    ("Boulevard Voltaire", "primary", 30, [(-700, 88), (700, 88)]),
    ("Avenue de la République", "primary", 26, [(128, 0), (300, 30), (480, 72), (700, 112)]),
    ("Boulevard de Magenta", "primary", 26, [(-170, -8), (-360, -56), (-700, -118)]),
    ("Boulevard Saint-Martin", "primary", 24, [(-172, 68), (-360, 108), (-700, 166)]),
    ("Rue du Faubourg du Temple", "secondary", 18, [(128, -84), (230, -160), (360, -248)]),
    ("Rue de Lancry", "secondary", 14, [(-40, -84), (-50, -190), (-64, -320)]),
    ("Rue du Temple", "secondary", 16, [(128, 88), (230, 160), (360, 236)]),
    ("Rue de la Roquette", "secondary", 14, [(-220, 88), (-236, 200), (-252, 330)]),
    ("Rue du Faubourg Saint-Antoine", "secondary", 14, [(300, 88), (360, 200), (430, 340)]),
    ("Rue de Bretagne", "secondary", 13, [(-120, -84), (-140, -220), (-160, -360)]),
    ("Rue de Turenne", "secondary", 12, [(20, 88), (26, 210), (32, 340)]),
    ("Rue du Parc Royal", "secondary", 12, [(-360, -84), (-372, -230), (-386, -380)]),
    ("Rue Oberkampf", "secondary", 16, [(300, 88), (420, 96), (560, 110)]),
]
PRIMARY_POLYS = [(n, k, w, p, line_buf(p, w)) for n, k, w, p in PRIMARY]
PRIMARY_UNION = unary_union([b for *_, b in PRIMARY_POLYS])

# ---------------------------------------------------------------- blocks
def zone_blocks(x0, z0, x1, z1, angle_deg, cell_w, cell_d, gap_w, gap_d, jitter=8):
    """Rotated grid of Paris-ish blocks inside a zone rectangle."""
    angle = math.radians(angle_deg)
    ca, sa = math.cos(angle), math.sin(angle)
    # rotate the zone rectangle to grid space
    corners = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
    inv = [((x*ca + z*sa), (-x*sa + z*ca)) for x, z in corners]
    minx = min(p[0] for p in inv); maxx = max(p[0] for p in inv)
    minz = min(p[1] for p in inv); maxz = max(p[1] for p in inv)
    zone_poly = Polygon([(x*ca - z*sa, x*sa + z*ca) for x, z in inv])
    blocks = []
    z = minz + 4
    while z < maxz - 30:
        x = minx + 4
        row_h = cell_d + random.uniform(-jitter, jitter)
        while x < maxx - 30:
            w = cell_w + random.uniform(-jitter, jitter)
            d = row_h
            # gaps are the streets; block occupies [x, x+w] x [z, z+d]
            pts = []
            for dx, dz in ((0, 0), (w, 0), (w, d), (0, d)):
                gx, gz = x + dx, z + dz
                # back to world
                wx = gx*ca - gz*sa
                wz = gx*sa + gz*ca
                pts.append([wx, wz])
            poly = Polygon(pts)
            if poly.is_valid and poly.area > 900:
                clipped = poly.intersection(zone_poly)
                if clipped.geom_type == "Polygon" and clipped.area > 900:
                    blocks.append(clipped)
            x += w + gap_w
        z += row_h + gap_d
    return blocks

def build_block_buildings(block, hero: bool, out: list, rng):
    """Ring a block with building parcels; add courtyard infill for big blocks."""
    if block.is_empty:
        return
    if block.geom_type == "MultiPolygon":
        for g in block.geoms:
            build_block_buildings(g, hero, out, rng)
        return
    if block.geom_type != "Polygon" or block.area < 350:
        return
    # sidewalk + setback from block edge
    setback = 5.0
    depth = 16.0 if hero else 18.0
    try:
        inner = block.buffer(-setback, join_style=2)
    except Exception:
        return
    if inner.is_empty or inner.area < 80:
        return
    if inner.geom_type == "MultiPolygon":
        inner = max(inner.geoms, key=lambda g: g.area)
    if inner.geom_type != "Polygon":
        return
    ext = list(inner.exterior.coords)[:-1]
    n = len(ext)
    for i in range(n):
        x1, z1 = ext[i]; x2, z2 = ext[(i+1) % n]
        ex, ez = x2-x1, z2-z1
        L = math.hypot(ex, ez)
        if L < 6:
            continue
        ux, uz = ex/L, ez/L
        # inward normal from polygon orientation (robust for carved blocks)
        area2 = 0.0
        for k in range(len(ext)):
            ax, az = ext[k]; bx, bz = ext[(k+1) % len(ext)]
            area2 += ax*bz - bx*az
        if area2 > 0:
            nx, nz = -uz, ux      # CCW: interior on the left
        else:
            nx, nz = uz, -ux
        # parcel along the edge
        pos = 0.0
        while pos < L - 5:
            w = rng.choice((10, 12, 14, 16, 18)) if hero else rng.choice((16, 20, 24, 28))
            w = min(w, L - pos)
            if w < 7:
                break
            gap = 0.6
            if w - gap < 5:
                break
            # rectangle from edge inward
            ax, az = x1 + ux*(pos+gap/2), z1 + uz*(pos+gap/2)
            bx, bz = x1 + ux*(pos+w-gap/2), z1 + uz*(pos+w-gap/2)
            d = depth * rng.uniform(0.82, 1.12)
            p = [[ax, az], [bx, bz], [bx + nx*d, bz + nz*d], [ax + nx*d, az + nz*d]]
            # keep inside a slightly expanded block (avoid poking through)
            pp = Polygon(p)
            if pp.is_valid and pp.area > 28 and pp.intersection(PRIMARY_UNION).area < 3 and pp.intersection(SQUARE).area < 3:
                levels = rng.choices((5, 6, 6, 6, 7), weights=(1, 4, 5, 3, 2))[0]
                out.append({
                    "poly": [[round(x, 1), round(z, 1)] for x, z in p],
                    "levels": levels,
                    "height": round(levels*3.05 + 0.6, 2),
                    "roof": 4.4 if levels >= 5 else 3.2,
                    "kind": "haussmann",
                    "hero": bool(hero),
                    "shop": True,
                })
            pos += w
    # courtyard infill
    if block.area > 4200 and rng.random() < 0.75:
        try:
            core = inner.buffer(-(depth + 4), join_style=2)
        except Exception:
            core = None
        if core is not None and not core.is_empty and core.area > 500:
            c = core.representative_point()
            w = min(24, max(12, core.area ** 0.5 * 0.45))
            d = min(20, max(10, core.area ** 0.5 * 0.35))
            p = rect_poly(c.x, c.y, w, d, rng.uniform(-0.1, 0.1))
            out.append({"poly": [[round(x, 1), round(z, 1)] for x, z in p],
                        "levels": rng.choice((4, 5, 6)), "height": 0,
                        "roof": 3.6, "kind": "haussmann", "hero": bool(hero), "shop": False})

# ---------------------------------------------------------------- main
def main():
    rng = random.Random(20261017)
    buildings = []

    # Hero perimeter blocks around the square (explicit, irregular Paris ring)
    hero_blocks = [
        # north of Bd du Temple (front at z=-97)
        Polygon(chamfer_rect(-250, -230, -40, -97, 8)),
        Polygon(chamfer_rect(-40, -230, 128, -97, 8)),
        # south of Bd Voltaire
        Polygon(chamfer_rect(-250, 101, -20, 250, 8)),
        Polygon(chamfer_rect(-20, 101, 140, 250, 8)),
        Polygon(chamfer_rect(140, 101, 320, 250, 8)),
        # east of Ave République
        Polygon(chamfer_rect(128, -97, 330, 20, 8)),
        Polygon(chamfer_rect(128, 20, 330, 101, 8)),
        # west of Magenta / Saint-Martin
        Polygon(chamfer_rect(-330, -97, -178, 10, 8)),
        Polygon(chamfer_rect(-330, 10, -178, 101, 8)),
        # NW / SW corner blocks
        Polygon(chamfer_rect(-430, -230, -250, -97, 8)),
        Polygon(chamfer_rect(-430, 101, -250, 250, 8)),
        # NE / SE corner blocks
        Polygon(chamfer_rect(128, -230, 330, -97, 8)),
        Polygon(chamfer_rect(330, 101, 520, 250, 8)),
    ]
    kept = []
    for b in hero_blocks:
        b2 = b.difference(PRIMARY_UNION.buffer(1)).difference(SQUARE.buffer(2))
        if b2.is_empty:
            continue
        kept.append(b2)
        build_block_buildings(b2, True, buildings, rng)

    # Outer zones (rotated grids, simplified buildings)
    zones = [
        (-680, -540, 680, -235, 6, 104, 74, 16, 15),
        (-680, 255, 680, 540, -9, 108, 76, 17, 15),
        (335, -235, 680, 255, 21, 100, 78, 18, 16),
        (-680, -235, -435, 255, -17, 96, 72, 17, 15),
        (-435, -235, -250, -100, 3, 88, 70, 15, 14),
        (128, -235, 335, -100, 13, 86, 68, 15, 14),
    ]
    for x0, z0, x1, z1, ang, cw, cd, gw, gd in zones:
        for b in zone_blocks(x0, z0, x1, z1, ang, cw, cd, gw, gd):
            b2 = b.difference(PRIMARY_UNION.buffer(1)).difference(SQUARE.buffer(2))
            if b2.is_empty:
                continue
            build_block_buildings(b2, False, buildings, rng)

    # de-duplicate & validate
    clean = []
    seen = set()
    for b in buildings:
        p = b["poly"]
        if len(p) < 4 or poly_area(p) < 25:
            continue
        key = tuple((round(x, 0), round(z, 0)) for x, z in p)
        if key in seen:
            continue
        seen.add(key)
        if b["height"] <= 0:
            b["height"] = round(b["levels"]*3.05 + 0.6, 2)
        clean.append(b)
    clean = [b for b in clean if abs(centroid(b["poly"])[0]) < 665 and abs(centroid(b["poly"])[1]) < 535]
    for b in clean:
        c = centroid(b["poly"])
        if SQUARE.contains(Point(c)) or SQUARE.buffer(1).contains(Point(c)):
            continue
        if PRIMARY_UNION.contains(Point(c)):
            continue
        if math.hypot(c[0], c[1]) < 340:
            b["hero"] = True
    for i, b in enumerate(clean):
        b["id"] = f"b{i:04d}"
    print("buildings", len(clean), "hero", sum(1 for b in clean if b["hero"]))

    # Roads
    roads = []
    for i, (n, k, w, p, _) in enumerate(PRIMARY_POLYS):
        roads.append({"id": f"r{i:03d}", "kind": k, "width": w,
                      "line": [[round(x, 1), round(z, 1)] for x, z in p], "name": n})
    # Square perimeter roads (so the square reads as a square, not a hole)
    roads += [
        {"id": "r100", "kind": "primary", "width": 22, "line": [[128, -72], [128, 72]], "name": "Place de la République 东侧"},
        {"id": "r101", "kind": "primary", "width": 22, "line": [[-160, -72], [-160, 72]], "name": "Place de la République 西侧"},
        {"id": "r102", "kind": "pedestrian", "width": 10, "line": [[-150, 72], [110, 72]], "name": "广场南侧步行道"},
        {"id": "r103", "kind": "pedestrian", "width": 10, "line": [[-150, -72], [110, -72]], "name": "广场北侧步行道"},
    ]

    # Areas
    areas = [
        {"id": "a000", "kind": "plaza", "name": "Place de la République",
         "poly": [[round(x, 1), round(z, 1)] for x, z in list(SQUARE.exterior.coords)[:-1]]},
    ]
    # park strips / green
    for i, (x0, z0, x1, z1) in enumerate([(-150, -60, -115, -20), (-150, 20, -115, 60),
                                          (70, -60, 110, -30), (70, 32, 110, 62)]):
        areas.append({"id": f"a1{i:02d}", "kind": "grass", "name": "广场绿地",
                      "poly": chamfer_rect(x0, z0, x1, z1, 4)})
    # water basin around monument
    water = []
    for i in range(48):
        a = 2*math.pi*i/48
        water.append([round(-30 + 22*math.cos(a), 1), round(0 + 22*math.sin(a), 1)])
    areas.append({"id": "a200", "kind": "water", "name": "纪念碑环形水池", "poly": water})

    # Trees: boulevards + square perimeter
    trees = []
    def tree_row(line, offset, step=14, phase=0.0):
        pts = []
        for i in range(len(line)-1):
            x1, z1 = line[i]; x2, z2 = line[i+1]
            L = math.hypot(x2-x1, z2-z1)
            if L < 1: continue
            ux, uz = (x2-x1)/L, (z2-z1)/L
            nx, nz = -uz, ux
            t = phase
            while t < L:
                for s in (-1, 1):
                    x = x1 + ux*t + nx*offset*s
                    z = z1 + uz*t + nz*offset*s
                    if not SQUARE.contains(Point(x, z)) or abs(x+30) > 30:
                        pts.append([round(x, 1), round(z, 1), round(rng.uniform(0.85, 1.2), 2)])
                t += step
        return pts
    for n, k, w, p, _ in PRIMARY_POLYS:
        if k in ("primary", "secondary"):
            trees += tree_row(p, w/2 + 4.0, 22, 5)
    # square edge rows
    for z in (-64, 64):
        for x in range(-148, 112, 15):
            if abs(x+30) > 26:
                trees.append([x, z + rng.uniform(-1.2, 1.2), round(rng.uniform(0.9, 1.15), 2)])
    # de-dup trees near buildings/water
    tree_pts = []
    seen_t = set()
    for x, z, s in trees:
        key = (round(x/4), round(z/4))
        if key in seen_t: continue
        if not (-680 < x < 680 and -540 < z < 540): continue
        seen_t.add(key); tree_pts.append([x, z, s])
    print("trees", len(tree_pts))

    # POIs
    pois = [
        {"id": "poi-monument", "kind": "monument", "name": "Monument à la République", "x": -30, "z": 0, "yaw": 0},
        {"id": "poi-fountain", "kind": "fountain", "name": "纪念碑环形水池", "x": -30, "z": 0, "yaw": 0},
        {"id": "poi-metro-b", "kind": "metro", "name": "République · 地铁 B 口", "x": -26, "z": -62, "yaw": 90},
        {"id": "poi-metro-c", "kind": "metro", "name": "République · 地铁 C 口", "x": 40, "z": 62, "yaw": 270},
        {"id": "poi-kiosk", "kind": "kiosk", "name": "莫里斯广告柱", "x": 40, "z": 24, "yaw": 0},
        {"id": "poi-cafe", "kind": "cafe", "name": "Le République 咖啡露台", "x": 52, "z": -58, "yaw": 180},
        {"id": "poi-scaffold", "kind": "scaffold", "name": "东北立面修缮", "x": 94, "z": -62, "yaw": 0},
        {"id": "poi-bus", "kind": "bus", "name": "伏尔泰大道公交站", "x": 12, "z": 68, "yaw": 0},
        {"id": "poi-police", "kind": "police", "name": "第 11 区警署（调度点）", "x": -260, "z": -150, "yaw": 0},
    ]

    data = {
        "meta": {
            "name": "Place de la République · Paris (procedural fallback)",
            "origin": [48.8675, 2.3633],
            "extent": {"w": 1300, "h": 1050},
            "source": "procedural",
            "buildings": len(clean), "roads": len(roads), "trees": len(tree_pts),
            "note": "Structured fallback matching the square/boulevards; replace with OSM footprints when available."
        },
        "buildings": clean, "roads": roads, "areas": areas,
        "trees": tree_pts, "pois": pois, "blocks": len(kept),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print("wrote", OUT, OUT.stat().st_size//1024, "KB")

if __name__ == "__main__":
    main()
