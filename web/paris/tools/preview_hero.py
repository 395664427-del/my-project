#!/usr/bin/env python3
"""Hero-area QA preview: the square itself at 1:1 with the demo layout.

Draws the real BD TOPO buildings, plaza polygon, roads, the OSM hero footprints,
OSM POIs (cafés/benches/metro/fountain/artwork), and the 8 demo cameras, so the
3D/Blender pass can see exactly where everything sits.

Output: data/osm/preview-hero.png
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PARIS = os.path.dirname(HERE)
D = os.path.join(PARIS, "data", "osm")

HALF = 230.0          # view window: +-230 m around the square centre
CX, CZ = 44.0, -6.0   # roughly the square centre

COL = {"plaza": "#E5DCCB", "park": "#CFE0BF", "water": "#A9C7DF",
       "pavement": "#E9E4DA", "grass": "#CFE0BF"}
KIND_MARK = {"monument": ("*", "#B8860B", 210, "Monument"),
             "fountain": ("o", "#2E7CF6", 46, "Fontaine"),
             "metro": ("s", "#0A59F7", 42, "Métro"),
             "artwork": ("^", "#7326FF", 34, "Artwork"),
             "cafe": ("o", "#8A6D3B", 18, "Café"),
             "bench": (".", "#6D6D6D", 12, "Banc"),
             "bus": ("h", "#ED6F21", 30, "Bus"),
             "police": ("P", "#E84026", 55, "Police")}


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon as MPoly

    city = json.load(open(os.path.join(D, "city.bdtopo.json")))
    pois = json.load(open(os.path.join(D, "pois.extra.json")))
    metro = json.load(open(os.path.join(D, "metro_entrances.json")))["entrances"]
    hero = json.load(open(os.path.join(D, "hero-buildings.geojson")))
    layout = json.load(open(os.path.join(PARIS, "data", "layout.json")))

    fig, ax = plt.subplots(figsize=(12, 12), dpi=160)
    ax.set_facecolor("#F1F3F5")
    for a in city["areas"]:
        ax.add_patch(MPoly(a["poly"], closed=True, facecolor=COL.get(a["kind"], "#EEE"),
                           edgecolor="none", zorder=1))
    for r in city["roads"]:
        xs = [p[0] for p in r["line"]]
        zs = [p[1] for p in r["line"]]
        lw = max(0.6, r["width"] * 0.12)
        col = {"primary": "#8E9298", "secondary": "#9BA0A6", "residential": "#A8ADB3",
               "service": "#B4B9BF", "pedestrian": "#C3C7CC", "footway": "#CFD3D7"}.get(r["kind"], "#B0B5BA")
        ax.plot(xs, zs, color=col, lw=lw, solid_capstyle="round", zorder=2)
    for b in city["buildings"]:
        h = b["height"] + b["roof"]
        s = 0.60 + min(0.30, h / 120.0)
        ax.add_patch(MPoly(b["poly"], closed=True, facecolor=(s * 0.97, s * 0.94, s * 0.89),
                           edgecolor="#6B6459", lw=0.3, zorder=3))
    # OSM hero footprints: thin red outline on top of the BD TOPO massing
    for f in hero["features"]:
        xs = [c[0] for c in f["geometry"]["coordinates"][0]]
        zs = []
        from_lon = [(lon - 2.3633) * 73100 for lon in xs]
        zs = [(48.8675 - c[1]) * 110540 for c in f["geometry"]["coordinates"][0]]
        ax.plot(from_lon, zs, color="#C0392B", lw=0.35, alpha=0.55, zorder=4)
    for p in pois:
        m = KIND_MARK.get(p["kind"])
        if not m:
            continue
        ax.scatter(p["x"], p["z"], marker=m[0], c=m[1], s=m[2], zorder=6,
                   edgecolors="white", linewidths=0.4)
    for e in metro:
        ax.annotate(e["ref"] or "", (e["x"], e["z"]), textcoords="offset points",
                    xytext=(5, 4), fontsize=7, color="#0A59F7", zorder=7)
    for cam in layout.get("cameras", []):
        x, z = cam["pos"][0], cam["pos"][2]
        ax.scatter([x], [z], marker="v", c="#E84026", s=70, zorder=8,
                   edgecolors="white", linewidths=0.6)
        ax.annotate(cam["label"], (x, z), textcoords="offset points", xytext=(5, 5),
                    fontsize=7, color="#8A2A16", zorder=8)
    meta = layout.get("meta") or {}
    poly = meta.get("plazaPoly")
    if poly:
        ax.add_patch(MPoly([[q[0], q[1]] for q in poly], closed=True, fill=False,
                           edgecolor="#0A59F7", lw=1.6, ls="--", zorder=9))
    mon = meta.get("monument")
    if mon:
        ax.scatter([mon["x"]], [mon["z"]], marker="*", c="#B8860B", s=320,
                   edgecolors="white", linewidths=0.7, zorder=10)
        ax.annotate(f"Monument {mon['x']:.1f},{mon['z']:.1f}", (mon["x"], mon["z"]),
                    textcoords="offset points", xytext=(8, -14), fontsize=7.5, color="#7A5A00")
    handles = [plt.Line2D([], [], marker=m[0], color="none", markerfacecolor=m[1],
                          markeredgecolor="white", markersize=7, label=m[3])
               for m in KIND_MARK.values()]
    handles.append(plt.Line2D([], [], color="#0A59F7", ls="--", label="layout.meta.plazaPoly"))
    handles.append(plt.Line2D([], [], color="#C0392B", lw=0.8, label="OSM hero footprints"))
    ax.legend(handles=handles, loc="lower left", fontsize=7, frameon=True, ncol=2)
    ax.set_xlim(CX - HALF, CX + HALF)
    ax.set_ylim(CZ + HALF, CZ - HALF)
    ax.set_aspect("equal")
    ax.set_xlabel("x (m, east)")
    ax.set_ylabel("z (m, south)")
    ax.set_title("Place de la République · hero area QA\n"
                 f"BD TOPO massing + OSM hero footprints ({hero['count']}) + "
                 f"OSM POIs ({len(pois)}) + {len(layout.get('cameras', []))} cameras",
                 fontsize=10)
    ax.grid(True, color="white", lw=0.6, alpha=0.9)
    ax.text(0.99, 0.01, "SIMULATION base · IGN BD TOPO / OSM ODbL", transform=ax.transAxes,
            ha="right", fontsize=6, color="#666666")
    fig.tight_layout()
    out = os.path.join(D, "preview-hero.png")
    fig.savefig(out)
    print(f"preview -> {out}")


if __name__ == "__main__":
    main()
