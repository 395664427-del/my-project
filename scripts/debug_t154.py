import faulthandler, json, os, sys, time
from pathlib import Path
REPO = Path(__file__).resolve().parents[1]
os.environ.setdefault("PANOPTES_MODEL_URL_ALLOWED_HOSTS",
    "st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com")
sys.path.insert(0, str(REPO / "src"))
from fastapi.testclient import TestClient
from panoptes.platform.app import create_app
from panoptes.platform.config import get_settings

H = {"X-Panoptes-Client": "web", "Accept-Language": "zh"}
faulthandler.dump_traceback_later(75, repeat=True)
settings = get_settings()
client = TestClient(create_app(settings))
r = client.post("/api/auth/login", headers=H, json={
    "username": settings.bootstrap_admin, "password": settings.bootstrap_password})
print("login", r.status_code, flush=True)
t0 = time.time()
r = client.post("/api/agent/chat", headers=H, json={
    "text": "这段视频是什么球类运动？各自击打了几次？",
    "video_ids": ["v_378b0de715ac89ac"], "mode": "auto"})
print("chat", r.status_code, round(time.time()-t0,1), flush=True)
data = r.json()
answer = (data.get("answer") or {})
print(json.dumps({"routing": {k: data.get("routing", {}).get(k) for k in ("engine","tools","legacy_label")},
                  "answer": str((answer.get("text") or {}).get("zh") or "")[:800],
                  "tools": [(t.get("tool"), t.get("summary")) for t in (data.get("chat") or {}).get("tool_trace") or []]},
                 ensure_ascii=False, indent=2), flush=True)
faulthandler.cancel_dump_traceback_later()
os._exit(0)
