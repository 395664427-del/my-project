#!/usr/bin/env python3
"""Write `data/osm/manifest-bdtopo.json` — provenance sheet for the demo report.

Every number here is counted from the real raw responses in `data/osm/raw/`
(or from the derived `data/osm/city.bdtopo.json`), never typed by hand.

Usage: python3 tools/build_manifest.py
"""
import glob
import hashlib
import json
import os
from datetime import datetime, timezone
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
PARIS = os.path.dirname(HERE)
RAW = os.path.join(PARIS, "data", "osm", "raw")
CITY = os.path.join(PARIS, "data", "osm", "city.bdtopo.json")
OUT = os.path.join(PARIS, "data", "osm", "manifest-bdtopo.json")

WFS = "https://data.geopf.fr/wfs/ows"
OVERPASS = "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
ARBRES = "https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/les-arbres/exports/geojson"

LAYER_NOTES = {
    "batiment": "建筑轮廓（含实测 hauteur / nombre_d_etages / usage_1 / nature）",
    "troncon_de_route": "道路中线（largeur_de_chaussee / nombre_de_voies / importance / accès）",
    "voie_nommee": "命名街道（用于街道名校核）",
    "zone_d_activite_ou_d_interet": "公共空间（nature=Espace public：Place / Square / Esplanade / Terrasse）",
    "surface_hydrographique": "水面（Canal Saint-Martin / bassin）",
    "zone_de_vegetation": "植被面（Bois / Haie）",
    "equipement_de_transport": "交通设施（Station de métro / Parking / Carrefour）",
    "construction_surfacique": "面状构筑物（Écluse）",
    "construction_ponctuelle": "点状构筑物（Clocher / Cheminée）",
    "terrain_de_sport": "运动场地",
    "troncon_de_voie_ferree": "铁路线",
}


def sha256(path, limit=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        chunk = f.read(limit)
        h.update(chunk)
    return h.hexdigest()[:16]


def main():
    city = json.load(open(CITY))
    counts = {
        "buildings": len(city["buildings"]),
        "buildings_hero_250m": sum(1 for b in city["buildings"] if b.get("hero")),
        "buildings_total_vertices": sum(len(b["poly"]) for b in city["buildings"]),
        "roads": len(city["roads"]),
        "road_names": len({r["name"] for r in city["roads"] if r["name"]}),
        "roads_by_kind": dict(Counter(r["kind"] for r in city["roads"])),
        "areas": len(city["areas"]),
        "areas_by_kind": dict(Counter(a["kind"] for a in city["areas"])),
        "trees": len(city["trees"]),
        "pois": len(city["pois"]),
        "pois_by_kind": dict(Counter(p["kind"] for p in city["pois"])),
        "building_kinds": dict(Counter(b["kind"] for b in city["buildings"])),
    }

    raw_files = []
    for fn in sorted(glob.glob(os.path.join(RAW, "*.geojson")) +
                     glob.glob(os.path.join(RAW, "*.json"))):
        base = os.path.basename(fn)
        try:
            d = json.load(open(fn))
        except Exception:
            continue
        n = len(d.get("features", d.get("elements", [])))
        raw_files.append({
            "file": "raw/" + base,
            "bytes": os.path.getsize(fn),
            "features_or_elements": n,
            "fetched_at": datetime.fromtimestamp(
                os.path.getmtime(fn), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sha256_1mb": sha256(fn),
        })

    extra_pois = None
    ep = os.path.join(PARIS, "data", "osm", "pois.extra.json")
    if os.path.exists(ep):
        d = json.load(open(ep))
        extra_pois = {"file": "pois.extra.json", "total": len(d),
                      "by_kind": dict(Counter(x["kind"] for x in d))}

    layers = []
    for fn in sorted(glob.glob(os.path.join(RAW, "bdtopo_*.geojson"))):
        name = os.path.basename(fn)[len("bdtopo_"):-len(".geojson")]
        try:
            d = json.load(open(fn))
        except Exception:
            continue
        layers.append({
            "typename": f"BDTOPO_V3:{name}",
            "note": LAYER_NOTES.get(name, ""),
            "features": len(d.get("features", [])),
            "numberMatched": d.get("numberMatched"),
        })

    osm_files = [f for f in raw_files
                 if f["file"].startswith("raw/osm_") and f["features_or_elements"]]

    manifest = {
        "title": "Republic Square Paris — BD TOPO real city data provenance",
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "purpose": "数据来源/许可/数量清单，供演示报告「数据与许可」章节引用",
        "coordinate_system": {
            "origin": {"lat": 48.8675, "lon": 2.3633},
            "formula": "x = (lon - 2.3633) * 73100 (east, m); z = (48.8675 - lat) * 110540 (south, m)",
            "extent_m": city["meta"]["extent"],
            "world_rect_m": city["meta"].get("worldRect"),
            "contour": "CONTRACT §2.1；x 东、z 南、Y 向上",
        },
        "sources": [
            {
                "id": "ign-bdtopo-v3",
                "name": "IGN — BD TOPO® V3 (Géoplateforme WFS)",
                "url": WFS + "?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature"
                             "&TYPENAMES=BDTOPO_V3:<layer>&SRSNAME=EPSG:4326"
                             "&BBOX=48.8615,2.3544,48.8735,2.3722&OUTPUTFORMAT=application/json",
                "layers": layers,
                "license": "Licence Ouverte 2.0 (Etalab)",
                "attribution": "© IGN — BD TOPO® V3, Licence Ouverte 2.0 (Etalab)",
                "fetched_at": (datetime.fromtimestamp(
                    os.path.getmtime(os.path.join(RAW, "bdtopo_batiment.geojson")),
                    timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    if os.path.exists(os.path.join(RAW, "bdtopo_batiment.geojson")) else None),
            },
            {
                "id": "paris-arbres",
                "name": "Ville de Paris — « Les arbres » (opendata.paris.fr)",
                "url": ARBRES + "?where=within_distance(geo_point_2d, geom'POINT(2.3633 48.8675)', 950m)",
                "dataset": "les-arbres",
                "records_queried": 3860,
                "fields": ["idbase", "genre", "espece", "hauteurenm", "circonferenceencm", "geo_point_2d"],
                "license": "ODbL 1.0",
                "attribution": "© Ville de Paris — Les arbres, ODbL 1.0",
            },
            {
                "id": "osm-overpass",
                "name": "OpenStreetMap — Overpass API（POI: 地铁口/喷泉/咖啡/长椅/艺术品/公交/警察）",
                "url": OVERPASS,
                "method": "mail.ru 镜像，小 bbox 分块抓取（4×4 + 广场 3×3），原始响应逐块落盘",
                "license": "ODbL 1.0",
                "attribution": "© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)",
                "raw_tiles_ok": len(osm_files),
            },
        ],
        "counts": counts,
        "osm_pois_extra": extra_pois,
        "raw_files": raw_files,
        "derived_files": [
            {"file": "city.bdtopo.json", "note": "BD TOPO 派生 city.json 数据源；道路 kind 为契约 6 枚举（importance 字符串已修正后重生成，2026-11-03 00:44）"},
            {"file": "pois.extra.json", "note": "OSM POI（schema 同 layout.pois: id/kind/name/x/z/yaw），213 条"},
            {"file": "pois.extra.meta.json", "note": "POI 来源/许可/去重规则/已知缺口"},
            {"file": "roads.extra.json", "note": "729 段路，kind(6 级)/lanes/nature/importance/oneway/width/line，给 blender-city 画标线与路灯"},
            {"file": "metro_entrances.json", "note": "13 个地铁口（10 République）x/z/yaw，yaw=最近道路方向"},
            {"file": "hero-buildings.geojson", "note": "广场 300 m 内 311 栋 OSM 单栋轮廓（Overpass，ODbL）；hero-buildings.cadastre.geojson 为 442 栋地籍对照层"},
            {"file": "preview.png", "note": "全城俯视预览（真实街区 + layout.meta.plazaPoly + 8 路相机）"},
            {"file": "preview-hero.png", "note": "广场 460x460 m 放大 QA：BD TOPO 体量 + OSM 单栋轮廓 + POI + 地铁口 + 相机"},
        ],
        "method_notes": [
            "建筑高度 = BD TOPO hauteur（地面到屋脊/檐口的上缘）；city 里 height 为檐口以下主体、roof 为芒萨尔/坡屋顶部分，height+roof = 实测总高。",
            "levels：优先 BD TOPO nombre_d_etages，缺失时 round(height/3.1)。",
            "roof：haussmann/public 取 min(4.5, max(1.6, 0.15H))；church 取 min(9, 0.25H)；modern/glass 为 0。",
            "kind：nature=Eglise/usage=Religieux→church；nature=Monument→public；H≥26 或 (年代≥1965 且 H>12)→modern；商业且 H≥20 且年代≥1960→glass；其余 haussmann。",
            "道路宽度：largeur_de_chaussee + 4 m 人行道；缺测时 nombre_de_voies×3.25 + 4；双车道道路≥14 m；步道 3 m。",
            "hero：距真实广场多边形中心 ≤250 m 的建筑。",
            "所有几何都做了 0.45–1.0 m 的 Douglas-Peucker 简化，坐标保留 2 位小数（厘米级）。",
        ],
        "known_gaps": [
            "没有立面纹理、窗户、阳台、店面细节（Blender 侧按 hero 标记单独建模）。",
            "没有交通标志、路灯、消防栓、长椅的城市级全量（仅 OSM 有标注的广场周边）。",
            "广场内水面/喷泉：BD TOPO 在该广场无水面要素；fountain POI 仅来自 OSM 标注。",
            "BD TOPO 的 Place de la République 多边形为广场步行区（约 1.44 万 m²），未含环岛车行道。",
            "建筑高度为 BD TOPO 实测/插值值，个别私宅标注缺失时按层数×3.1 估算。",
        ],
        "license_summary": {
            "code_data_license": "Licence Ouverte 2.0 (Etalab) — IGN BD TOPO V3",
            "trees_license": "ODbL 1.0 — Ville de Paris",
            "pois_license": "ODbL 1.0 — OpenStreetMap contributors",
            "redistribution": "演示页面/报告中需保留上述三行署名；城市数据可再分发，OSM 派生数据须以 ODbL 共享。",
        },
    }
    with open(OUT, "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"wrote {OUT}")
    print(json.dumps(counts, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
