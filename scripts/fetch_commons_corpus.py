#!/usr/bin/env python3
"""批量抓取 Wikimedia Commons 公开视频/图像，生成检索演示语料（仅本地，不入库）。

用法：
    .venv/bin/python scripts/fetch_commons_corpus.py --videos 120
    .venv/bin/python scripts/fetch_commons_corpus.py --images 24

行为：
- 按场景查询 Commons `filetype:video` / `filetype:bitmap`，优先取 640px 转码衍生文件；
- 视频截取 14s、缩到 640 宽、H.264、去音轨，写入 var/demo_corpus/bulk/；
- 图像取 900px 缩略图写入 var/demo_corpus/queries/；
- 逐条记录标题 / 文件页 / 作者 / 许可证到 manifest.jsonl 与 SOURCES-bulk.md；
- 可重复运行：已抓过的标题与已存在的文件自动跳过；429 指数退避。

许可证：Commons 文本与媒体多为 CC BY-SA / CC0 / 公有领域；本目录仅本地演示，
再分发前必须按 SOURCES-bulk.md 核对署名与许可。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import requests

API = "https://commons.wikimedia.org/w/api.php"
UA = "VideoArtsRetrievalDemo/1.0 (local research demo; no redistribution; contact: local user)"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "var" / "demo_corpus" / "bulk"
QUERIES = ROOT / "var" / "demo_corpus" / "queries"
MANIFEST = ROOT / "var" / "demo_corpus" / "manifest.jsonl"
SOURCES = ROOT / "var" / "demo_corpus" / "SOURCES-bulk.md"

# 场景越具体，Commons 的检索越容易命中；每个查询最多取 N 条。
VIDEO_QUERIES = [
    ("city-street", "city street walking people"),
    ("tokyo", "Tokyo street Shibuya"),
    ("newyork", "New York street traffic"),
    ("night-city", "city skyline night"),
    ("hospital-corridor", "hospital corridor hallway"),
    ("operating-room", "operating room surgery"),
    ("ambulance", "ambulance emergency"),
    ("pharmacy", "pharmacy interior"),
    ("classroom", "classroom students learning"),
    ("lecture-hall", "university lecture hall"),
    ("exam", "students examination hall writing"),
    ("school-playground", "school playground children"),
    ("library", "library interior books"),
    ("factory-line", "factory assembly line"),
    ("robot-arm", "industrial robot arm"),
    ("warehouse", "warehouse forklift"),
    ("construction", "construction site crane"),
    ("office", "office workers computers"),
    ("computer-lab", "computer lab"),
    ("data-center", "data center server room"),
    ("restaurant-kitchen", "restaurant kitchen cooking"),
    ("chef", "chef cooking food"),
    ("bakery", "bakery bread baking"),
    ("coffee", "coffee shop barista"),
    ("supermarket", "supermarket shopping"),
    ("market", "farmers market vegetables"),
    ("mall", "shopping mall interior"),
    ("cinema", "cinema movie theater"),
    ("concert", "concert stage audience"),
    ("theater", "theatre stage performance"),
    ("museum", "museum gallery visitors"),
    ("art-gallery", "art exhibition paintings"),
    ("train-station", "train station platform"),
    ("subway", "metro subway train"),
    ("airport", "airport terminal passengers"),
    ("airplane", "airplane takeoff landing"),
    ("bus", "city bus driving"),
    ("highway", "highway traffic cars"),
    ("bridge", "bridge river"),
    ("tunnel", "road tunnel"),
    ("port", "port container ship crane"),
    ("cargo-ship", "cargo ship sea"),
    ("fishing", "fishing boat sea"),
    ("sailing", "sailboat sailing"),
    ("beach", "beach waves people"),
    ("swimming", "swimming pool"),
    ("mountain", "mountain landscape hiking"),
    ("forest", "forest trees walking"),
    ("waterfall", "waterfall nature"),
    ("river", "river landscape"),
    ("desert", "desert sand landscape"),
    ("snow", "snow winter street"),
    ("rain", "rain street umbrella"),
    ("sunset", "sunset sky clouds"),
    ("farm", "farm tractor field"),
    ("greenhouse", "greenhouse vegetables"),
    ("vineyard", "vineyard grapes"),
    ("cattle", "cattle farm cows"),
    ("wind-farm", "wind turbines landscape"),
    ("solar", "solar panels farm"),
    ("power-plant", "power plant cooling tower"),
    ("refinery", "oil refinery industrial"),
    ("laboratory", "science laboratory scientists"),
    ("microscope", "microscope research"),
    ("3d-printer", "3d printer printing"),
    ("drone", "aerial drone city view"),
    ("helicopter", "helicopter flying"),
    ("police", "police officers patrol"),
    ("fire-truck", "firefighters fire truck"),
    ("parade", "military parade soldiers"),
    ("protest", "protest crowd demonstration"),
    ("marathon", "marathon runners race"),
    ("soccer", "soccer football match"),
    ("basketball", "basketball game"),
    ("gymnastics", "gymnastics performance"),
    ("dance", "dance performance stage"),
    ("wedding", "wedding ceremony"),
    ("church", "church interior"),
    ("temple", "temple japan"),
    ("mosque", "mosque interior"),
    ("park", "park picnic people"),
    ("zoo", "zoo animals visitors"),
    ("aquarium", "aquarium fish tank"),
    ("dog", "dog walking park"),
    ("horse", "horse riding"),
    ("fashion", "fashion runway model"),
    ("red-sweater", "red sweater person"),
    ("crowd", "crowd people walking"),
    ("escalator", "escalator shopping center"),
    ("parking", "parking garage cars"),
    ("gas-station", "gas station fuel"),
    ("car-driving", "car driving road"),
    ("motorcycle", "motorcycle riding"),
    ("bicycle", "bicycle cycling street"),
    ("ev-charging", "electric car charging station"),
    ("robotics", "robotics robot demonstration"),
    ("printing", "printing press newspaper"),
    ("textile", "textile weaving loom"),
    ("pottery", "pottery making wheel"),
    ("woodworking", "woodworking workshop"),
    ("welding", "welding metal sparks"),
    ("foundry", "metal foundry molten"),
    ("packaging", "food packaging factory"),
    ("bottling", "bottling plant drinks"),
    ("dairy", "dairy farm milking"),
    ("fish-market", "fish market vendors"),
    ("night-market", "night market food stalls"),
    ("fireworks", "fireworks festival"),
    ("carnival", "carnival parade costumes"),
    ("stadium", "stadium crowd football"),
    ("ice-skating", "ice skating rink"),
    ("skiing", "skiing snow slope"),
    ("surfing", "surfing waves"),
    ("diving", "scuba diving underwater"),
    ("balloon", "hot air balloon"),
    ("train-ride", "train window countryside"),
    ("laundry", "laundromat washing machines"),
    ("barber", "barber shop haircut"),
    ("hospital-waiting", "hospital waiting room"),
    ("elevator", "elevator interior people"),
    ("crosswalk", "pedestrian crosswalk"),
    ("playground", "children playground swings"),
    ("street-food", "street food cooking"),
    ("flower-shop", "flower shop flowers"),
    ("pet-shop", "pet shop animals"),
    ("hardware-store", "hardware store tools"),
    ("furniture", "furniture workshop"),
    ("glassblowing", "glassblowing workshop"),
    ("recycling", "recycling plant waste"),
    ("water-treatment", "water treatment plant"),
    ("satellite", "satellite launch rocket"),
    ("observatory", "observatory telescope"),
    ("volcano", "volcano eruption lava"),
    ("glacier", "glacier ice landscape"),
    ("cave", "cave interior"),
    ("safari", "safari wild animals"),
    ("bird", "birds flying nature"),
]

# 第二轮补充：用户点名的医院/学校/考试/工厂/影院，以及城市街景等高频检索场景。
EXTRA_QUERIES = [
    ("hospital-ward", "hospital ward patients"),
    ("hospital-er", "emergency room hospital"),
    ("hospital-hall", "hospital hallway"),
    ("nurses", "nurses hospital"),
    ("doctors", "doctors hospital"),
    ("exam-room", "students exam"),
    ("exam-hall", "examination students"),
    ("school-class", "school class students"),
    ("university", "university students campus"),
    ("factory-workers", "factory workers"),
    ("manufacturing", "manufacturing plant"),
    ("production-line", "production line"),
    ("cinema-audience", "cinema audience"),
    ("movie-theater", "movie theater"),
    ("newyork-street", "New York City street"),
    ("london-street", "London street"),
    ("paris-street", "Paris street"),
    ("office-workers", "office workers"),
    ("construction-workers", "construction workers"),
    ("restaurant", "restaurant interior"),
    ("train", "train railway"),
    ("park", "park people"),
    ("library", "library reading room"),
    ("stadium", "stadium crowd"),
    ("concert", "concert stage"),
    ("dance", "dance performance"),
    ("wedding", "wedding ceremony"),
    ("forest", "forest trees"),
    ("farm", "farm field"),
    ("street-food", "street food cooking"),
    ("night-market", "night market"),
    ("police", "police patrol"),
    ("firefighters", "firefighters"),
    ("parade", "parade marching"),
    ("protest", "protest crowd"),
    ("marathon", "marathon runners"),
    ("soccer", "soccer match"),
    ("basketball", "basketball game"),
    ("skiing", "skiing slope"),
    ("surfing", "surfing waves"),
    ("port", "port containers"),
    ("robotics", "robot demonstration"),
    ("welding", "welding sparks"),
    ("woodworking", "woodworking workshop"),
    ("pottery", "pottery wheel"),
    ("textile", "textile loom"),
    ("printing", "printing press"),
    ("recycling", "recycling plant"),
    ("wind", "wind turbine"),
    ("volcano", "volcano lava"),
    ("glacier", "glacier ice"),
    ("cave", "cave interior"),
    ("zoo", "zoo animals"),
    ("aquarium", "aquarium fish"),
    ("dog", "dog park"),
    ("horse", "horse riding"),
    ("crowd", "crowd walking"),
    ("escalator", "escalator"),
    ("parking", "parking garage"),
    ("gas", "gas station"),
    ("motorcycle", "motorcycle riding"),
    ("bicycle", "bicycle street"),
    ("drone", "drone aerial"),
    ("helicopter", "helicopter flight"),
    ("fireworks", "fireworks"),
    ("carnival", "carnival parade"),
    ("ice", "ice skating"),
    ("balloon", "hot air balloon"),
    ("laundry", "laundromat"),
    ("barber", "barber shop"),
    ("elevator", "elevator"),
    ("crosswalk", "pedestrian crossing"),
    ("flower", "flower shop"),
    ("pet", "pet shop"),
    ("hardware", "hardware store"),
    ("furniture", "furniture workshop"),
    ("glass", "glassblowing"),
    ("water", "water treatment"),
    ("space", "rocket launch"),
    ("observatory", "observatory telescope"),
    ("safari", "safari animals"),
    ("bird", "birds nature"),
]

# 第三轮：单位关键词广搜（Commons 对多词查询过严），靠标题命中与负向词保精度。
BROAD_QUERIES = [
    ("hospital", "hospital"),
    ("clinic", "clinic"),
    ("exam", "exam"),
    ("factory", "factory"),
    ("manufacturing", "manufacturing"),
    ("school", "school"),
    ("classroom", "classroom"),
    ("university", "university"),
    ("newyork", "New York"),
    ("london", "London"),
    ("paris", "Paris"),
    ("restaurant", "restaurant"),
    ("cafe", "cafe"),
    ("kitchen", "kitchen"),
    ("office", "office"),
    ("cinema", "cinema"),
    ("theater", "theater"),
    ("library", "library"),
    ("museum", "museum"),
    ("temple", "temple"),
    ("church", "church"),
    ("mosque", "mosque"),
    ("stadium", "stadium"),
    ("park", "park"),
    ("beach", "beach"),
    ("market", "market"),
    ("supermarket", "supermarket"),
    ("airport", "airport"),
    ("station", "station"),
    ("subway", "subway"),
    ("bus", "bus"),
    ("train", "train"),
    ("construction", "construction"),
    ("warehouse", "warehouse"),
    ("farm", "farm"),
    ("police", "police"),
    ("firefighters", "firefighters"),
    ("concert", "concert"),
    ("gym", "gym"),
    ("swimming", "swimming"),
    ("factory-floor", "factory floor"),
    ("hospital-room", "hospital room"),
    ("school-yard", "school yard"),
    ("exam-hall", "exam hall"),
    ("office-desk", "office desk"),
    ("movie-theater", "movie theater"),
    ("street-market", "street market"),
    ("train-platform", "train platform"),
    ("bus-stop", "bus stop"),
    ("construction-site", "construction site"),
]

# 第四轮：补「人物 + 衣着 / 职业角色」缺口。前几轮语料以场景为主，
# 用户点名的红毛衣女人、西部牛仔、宇航员，以及护士/消防员这类职业角色在库里没有样本。
GAP_QUERIES = [
    ("astronaut", "astronaut spacesuit"),
    ("spacewalk", "spacewalk spacesuit"),
    ("rodeo", "rodeo cowboy bull"),
    ("cowboy", "cowboy western horse"),
    ("firefighter", "firefighter firefighting"),
    ("nurses", "nurses hospital ward"),
    ("pilot", "pilot cockpit airplane"),
    ("soldiers", "soldiers military training"),
    ("fashion-model", "fashion model runway"),
    ("cyclist", "cyclist bicycle street"),
]

IMAGE_QUERIES = [
    ("street", "city street people"),
    ("hospital", "hospital corridor"),
    ("classroom", "classroom students"),
    ("factory", "factory assembly line"),
    ("cinema", "cinema theater seats"),
    ("kitchen", "restaurant kitchen chef"),
    ("market", "vegetable market stall"),
    ("office", "office desk computer"),
    ("train", "train station platform"),
    ("beach", "beach sea"),
    ("mountain", "mountain landscape nature"),
    ("red-sweater", "person wearing red sweater"),
    ("park", "public park trees"),
    ("museum", "museum hall"),
    ("laboratory", "science laboratory interior"),
    ("construction", "construction site"),
    ("night-city", "city skyline night"),
    ("farm", "farm field tractor"),
    ("sports", "running track athletes"),
    ("restaurant", "restaurant interior tables"),
    ("library", "library reading room"),
    ("supermarket", "supermarket aisle"),
    ("airport", "airport departure hall"),
    ("subway", "subway station platform"),
]

SKIP_WORDS = (
    "war", "combat", "shooting", "execution", "killing", "murder", "corpse",
    "nude", "naked", "sexual", "porn", "torture", "beheading", "suicide",
    "isis", "terror", "graphic", "wounded", "blood",
    # 与场景检索无关的题材：犯罪现场、执法记录仪、卫星数据动画、讲课录像
    "opens fire", "suspect", "shootout", "gun", "rifle", "arrest", "chase",
    "bodycam", "body camera", "dashcam", "dash cam", "raid", "criminal",
    "nasa", "goddard", "svs", "data visualization", "visualization",
    "simulation", "animation", "explainer", "press conference", "interview",
    "webinar", "keynote", "ted talk", "presentation", "conference talk",
    # 战争/灾难/政治/新闻类素材：与场景检索无关，也避免把伤者画面带进演示库
    "shelling", "airstrike", "air strike", "missile", "bombing", "bomb blast",
    "invasion", "refugee", "frontline", "donetsk", "kherson", "gaza",
    "ukraine", "israel", "palestin", "syria", "yemen", "afghan",
    "trump", "biden", "election", "campaign", "senator", "congress",
    "parliament", "white house", "oval office", "president", "prime minister",
    "news report", "briefing", "music video", "official video", "lyric video",
    "trailer", "teaser",
)

STOP_TOKENS = {
    "with", "from", "their", "there", "this", "that", "into", "over", "near",
    "video", "footage", "clip", "film", "movie", "scene", "shots", "shot",
    "walking", "walk", "people", "person", "during", "inside", "around",
}


def title_matches(title: str, query: str) -> bool:
    """标题至少要出现一个查询实词，压掉 Commons 搜索里语义漂移的结果。"""
    have = set(re.findall(r"[a-z]{4,}", title.lower()))
    want = {w for w in re.findall(r"[a-z]{4,}", query.lower()) if w not in STOP_TOKENS}
    if not want:
        return True
    return bool(have & want)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def slugify(text: str, limit: int = 48) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:limit] or hashlib.sha1(text.encode()).hexdigest()[:10]


def api(params: dict) -> dict:
    delay = 2.0
    for attempt in range(6):
        try:
            r = requests.get(API, params=params, headers={"User-Agent": UA}, timeout=45)
            if r.status_code in (429, 503, 502, 504):
                wait = delay * (attempt + 1)
                log(f"  API {r.status_code}; backoff {wait:.0f}s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as exc:
            if attempt == 5:
                log(f"  API failed: {exc}")
                return {}
            time.sleep(delay * (attempt + 1))
    return {}


def search(query: str, kind: str, limit: int) -> list[dict]:
    filetype = "video" if kind == "video" else "bitmap"
    params = {
        "action": "query", "format": "json", "formatversion": 2,
        "generator": "search",
        "gsrsearch": f"filetype:{filetype} {query}",
        "gsrnamespace": "6", "gsrlimit": str(limit),
        "prop": "videoinfo" if kind == "video" else "imageinfo",
    }
    if kind == "video":
        params["viprop"] = "url|size|mime|derivatives|extmetadata|dimensions"
        params["viurlwidth"] = "640"
    else:
        params["iiprop"] = "url|size|mime|extmetadata"
        params["iiurlwidth"] = "900"
    data = api(params)
    return list((data.get("query") or {}).get("pages") or [])


def info_of(page: dict, kind: str) -> dict:
    key = "videoinfo" if kind == "video" else "imageinfo"
    items = page.get(key) or []
    return items[0] if items else {}


def license_of(info: dict) -> tuple[str, str]:
    meta = info.get("extmetadata") or {}
    lic = str((meta.get("LicenseShortName") or {}).get("value") or "unknown")
    artist = re.sub(r"<[^>]+>", "", str((meta.get("Artist") or {}).get("value") or "")).strip()
    return lic, artist[:120]


def pick_video_source(info: dict) -> str:
    """优先 426/480 宽的小转码（抽帧只到 320 宽，够用且省流量）；其次 640；最后原片。"""
    ders = [d for d in (info.get("derivatives") or []) if d.get("src")]
    def score(d: dict) -> tuple:
        typ = str(d.get("type") or "")
        width = int(d.get("width") or 0)
        is_mp4 = "quicktime" in typ or "mp4" in typ
        if 420 <= width <= 500:
            near = 0
        elif width == 640:
            near = 1
        elif 500 < width <= 720:
            near = 2
        elif 0 < width < 420:
            near = 3
        else:
            near = 4
        return (near, 0 if is_mp4 else 1, width)
    if ders:
        ders.sort(key=score)
        return str(ders[0]["src"])
    return str(info.get("url") or "")


def download(url: str, dest: Path) -> bool:
    """用 curl 下载：requests 的 TLS 指纹会被 Wikimedia 稳定 429，curl 不受影响。"""
    tmp = dest.with_suffix(dest.suffix + ".part")
    delay = 8.0
    for attempt in range(7):
        cmd = [
            "curl", "-sSL", "--fail", "-A", UA,
            "--max-time", "240", "--max-filesize", "80000000",
            "-o", str(tmp), "-w", "%{http_code}", url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=260)
        except subprocess.TimeoutExpired:
            tmp.unlink(missing_ok=True)
            time.sleep(delay)
            continue
        code = (proc.stdout or "").strip()[-3:]
        if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1024:
            tmp.replace(dest)
            return True
        tmp.unlink(missing_ok=True)
        if code in ("429", "503", "502", "504") or proc.returncode == 22:
            wait = min(delay * (attempt + 1), 90.0)
            log(f"  download {code or proc.returncode}; backoff {wait:.0f}s")
            time.sleep(wait)
            continue
        log(f"  download failed rc={proc.returncode} {proc.stderr.strip()[:120]}")
        if attempt >= 2:
            return False
        time.sleep(delay)
    return False


def probe(path: Path) -> tuple[float, str]:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
             "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
        data = json.loads(out.stdout or "{}")
        duration = float((data.get("format") or {}).get("duration") or 0)
        kinds = {s.get("codec_type") for s in data.get("streams") or []}
        return duration, "video" if "video" in kinds else ""
    except Exception:  # noqa: BLE001
        return 0.0, ""


def transcode(src: Path, dest: Path, start: float, seconds: float) -> bool:
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-y",
        "-ss", f"{start:.2f}", "-i", str(src), "-t", f"{seconds:.2f}",
        "-vf", "scale=640:-2", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "27", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
        str(dest),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=180)
        return dest.exists() and dest.stat().st_size > 1024
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        log(f"  transcode failed: {getattr(exc, 'stderr', b'')[:200]}")
        dest.unlink(missing_ok=True)
        return False


def load_seen() -> set[str]:
    seen: set[str] = set()
    if MANIFEST.exists():
        for line in MANIFEST.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["title"])
            except Exception:  # noqa: BLE001
                pass
    return seen


def append_manifest(record: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def fetch_videos(target: int, per_query: int, queries: list[tuple[str, str]]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    seen = load_seen()
    existing = {p.name: p for p in OUT.glob("*.mp4")}
    made = 0
    for slug, query in queries:
        if made >= target:
            break
        log(f"query {slug}: {query}")
        pages = search(query, "video", per_query + 6)
        time.sleep(1.2)
        taken = 0
        for page in pages:
            if made >= target or taken >= per_query:
                break
            title = str(page.get("title") or "")
            if not title or title in seen:
                continue
            if any(w in title.lower() for w in SKIP_WORDS):
                continue
            if not title_matches(title, query):
                continue
            info = info_of(page, "video")
            if not str(info.get("mime") or "").startswith("video/"):
                continue
            duration = float(info.get("duration") or 0)
            # 只要 7 秒到 7 分钟：短源片体积小、场景更集中，避免为 14 秒片段拉整段长片。
            if duration < 7 or duration > 420:
                continue
            url = pick_video_source(info)
            if not url:
                continue
            digest = hashlib.sha1(title.encode()).hexdigest()[:8]
            name = f"demo_{slug}_{digest}.mp4"
            dest = OUT / name
            if dest in existing.values():
                continue
            tmp = OUT / f".{name}.src"
            log(f"  [{made + 1}/{target}] {title[:70]} ({duration:.0f}s)")
            if not download(url, tmp):
                tmp.unlink(missing_ok=True)
                time.sleep(1.5)
                continue
            real_dur, kind = probe(tmp)
            if kind != "video" or real_dur < 7:
                log("  unusable source; skip")
                tmp.unlink(missing_ok=True)
                time.sleep(1.2)
                continue
            start = 0.0 if real_dur <= 20 else min(real_dur * 0.25, 45.0)
            clip = min(14.0, max(6.0, real_dur - start))
            if not transcode(tmp, dest, start, clip):
                tmp.unlink(missing_ok=True)
                time.sleep(1.2)
                continue
            tmp.unlink(missing_ok=True)
            lic, artist = license_of(info)
            page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
            record = {
                "kind": "video", "file": name, "title": title, "query": query,
                "page": page_url, "license": lic, "artist": artist,
                "source_seconds": round(real_dur, 2), "clip_start": round(start, 2),
                "clip_seconds": round(clip, 2), "bytes": dest.stat().st_size,
                "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            append_manifest(record)
            seen.add(title)
            made += 1
            taken += 1
            log(f"    ok {name} {dest.stat().st_size // 1024} KB · {lic}")
            time.sleep(1.0)
    log(f"videos done: {made} new, {len(list(OUT.glob('*.mp4')))} total")


def fetch_images(limit: int) -> None:
    QUERIES.mkdir(parents=True, exist_ok=True)
    seen = load_seen()
    made = 0
    for slug, query in IMAGE_QUERIES:
        if made >= limit:
            break
        log(f"image query {slug}: {query}")
        pages = search(query, "image", 6)
        time.sleep(1.2)
        taken = 0
        for page in pages:
            if made >= limit or taken >= 1:
                break
            title = str(page.get("title") or "")
            if not title or title in seen:
                continue
            if any(w in title.lower() for w in SKIP_WORDS):
                continue
            if not title_matches(title, query):
                continue
            info = info_of(page, "image")
            mime = str(info.get("mime") or "")
            if not mime.startswith("image/") or mime == "image/svg+xml":
                continue
            url = str(info.get("thumburl") or info.get("url") or "")
            if not url:
                continue
            digest = hashlib.sha1(title.encode()).hexdigest()[:8]
            name = f"img_{slug}_{digest}.jpg"
            dest = QUERIES / name
            if dest.exists():
                taken += 1
                continue
            log(f"  image {title[:60]}")
            if not download(url, dest):
                dest.unlink(missing_ok=True)
                time.sleep(1.2)
                continue
            try:
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(dest),
                     "-vf", "scale=900:-2", "-q:v", "3", str(dest.with_suffix(".tmp.jpg"))],
                    check=True, capture_output=True, timeout=90)
                dest.with_suffix(".tmp.jpg").replace(dest)
            except subprocess.CalledProcessError:
                dest.unlink(missing_ok=True)
                continue
            lic, artist = license_of(info)
            page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
            append_manifest({
                "kind": "image", "file": name, "title": title, "query": query,
                "page": page_url, "license": lic, "artist": artist,
                "bytes": dest.stat().st_size,
                "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            })
            seen.add(title)
            made += 1
            taken += 1
            log(f"    ok {name} {dest.stat().st_size // 1024} KB · {lic}")
            time.sleep(0.8)
    log(f"images done: {made} new")


def write_sources() -> None:
    if not MANIFEST.exists():
        return
    rows = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except Exception:  # noqa: BLE001
            pass
    rows.sort(key=lambda r: (r.get("kind", ""), r.get("file", "")))
    lines = [
        "# Demo corpus sources（本地演示，不入库；再分发前核对许可）", "",
        f"共 {len(rows)} 条：视频 {sum(1 for r in rows if r.get('kind') == 'video')}，"
        f"图像 {sum(1 for r in rows if r.get('kind') == 'image')}。", "",
        "| 文件 | 标题 | 许可 | 作者 | 来源 |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        title = str(r.get("title", "")).replace("|", "\\|")
        artist = str(r.get("artist", "")).replace("|", "\\|")
        lines.append(
            f"| {r.get('file','')} | {title} | {r.get('license','')} | {artist} | {r.get('page','')} |")
    lines += ["", "抓取脚本：`scripts/fetch_commons_corpus.py`。"]
    SOURCES.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"sources written: {SOURCES} ({len(rows)} rows)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", type=int, default=0, help="目标新增视频数")
    ap.add_argument("--images", type=int, default=0, help="目标新增图像数")
    ap.add_argument("--per-query", type=int, default=3)
    ap.add_argument("--set", choices=("main", "extra", "broad", "gap", "all"), default="all",
                    help="main=首轮场景，extra=定向补场景，broad=单位关键词广搜，gap=人物衣着/职业缺口，all=全跑")
    args = ap.parse_args()
    if not args.videos and not args.images:
        ap.error("至少给 --videos 或 --images")
    queries: list[tuple[str, str]] = []
    if args.set in ("main", "all"):
        queries += VIDEO_QUERIES
    if args.set in ("extra", "all"):
        queries += EXTRA_QUERIES
    if args.set in ("broad", "all"):
        queries += BROAD_QUERIES
    if args.set in ("gap", "all"):
        queries += GAP_QUERIES
    if args.videos:
        fetch_videos(args.videos, args.per_query, queries)
    if args.images:
        fetch_images(args.images)
    write_sources()
    return 0


if __name__ == "__main__":
    sys.exit(main())
