"""只读诊断 + 有界复核复现：为什么 violence 重跑的命题全部 unreviewed？

加载 inv_8bbfefaca4a22c458bd6c937 的真实工作集与证据图，按生产路径重建 judge
条件并调用 _adjudicate_evidence_graph（最多 ~6 次 judge 模型调用），打印：
- resolved.configured / fast / strong / producer 模型选择
- ledger.can_afford_model_call（恢复态 vs 打开态）
- 每条命题复核后的 status / 四层 execution_status / limitations / reopens
不写库（不调 save_graph / 不消费 _runtime_updates）。
"""
import json, sys
from panoptes.cli import _cli_platform
from panoptes.agent import agent_runtime as ar
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.agent.session.service import InvestigationSession
from panoptes.agent.session.invocation import ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.evidence import store as evidence_store

INV = "inv_8bbfefaca4a22c458bd6c937"
CONV = "c_bf9849c5868001f3"
VID = "v_ad513849a90068e0"

settings, db, box, user, tenant = _cli_platform()
tid, uid = user["tenant_id"], user["id"]
rows = db.query("SELECT text FROM messages WHERE conversation_id=? AND tenant_id=? AND user_id=? AND role='user' ORDER BY created_at LIMIT 1", (CONV, tid, uid))
prompt = rows[0]["text"]
print("prompt head:", prompt[:120].replace("\n", " "), flush=True)

store = InvestigationSessionStore(db, tenant_id=tid, user_id=uid)
ws = store.current_working_set(INV)
print("working set revision:", ws.revision, flush=True)
graph = evidence_store.EvidenceGraphStore(db, tenant_id=tid, user_id=uid).load_graph(INV)
print("graph claims:", len(graph.claims), "observations:", len(graph.observations), flush=True)
for c in graph.claims[:3]:
    print("  claim", c.claim_id[-14:], c.status, "body_eligible:", c.body_eligible, "type:", c.claim_type, flush=True)

led = InvestigationSession._restore_ledger(ws.budget_ledger)
print("restored ledger: status=", led.status, "balance=", led.balance_state,
      "can_afford=", led.can_afford_model_call(1), flush=True)
led.status = "active"  # 模拟 turn 进行中（_finish_turn 才 close）
print("opened ledger can_afford:", led.can_afford_model_call(1), flush=True)

runtime = ar.PanoptesAgentRuntime(settings)
prepared = runtime._prepare(
    db, settings, box, tenant_id=tid, user_id=uid, profile_id="",
    lang="zh", text=prompt, history=[],
    context={"pack": "", "reasoning": "auto", "effort": "max", "video_ids": [VID], "video_id": VID},
    conversation_id=CONV,
)
resolved = prepared.resolved
print("resolved:", None if resolved is None else {
    "configured": getattr(resolved, "configured", None),
    "fast": getattr(resolved, "fast_model", ""),
    "strong": getattr(resolved, "strong_model", ""),
    "source": getattr(resolved, "source", ""),
}, flush=True)
if prepared.scope is None:
    print("PREPARE FAILED:", prepared.failure, flush=True)
    sys.exit(1)

wrapper = ToolInvocationWrapper(
    db, tenant_id=tid, user_id=uid,
    trace_id=ws.trace_cursor.trace_id, run_id=ws.trace_cursor.run_id,
    turn_id="turn_repro", investigation_id=INV,
    tools=[], ledger=led, config_hash="repro_review",
)
adapter = SessionRuntimeAdapter(
    runtime, invocations=wrapper, working_set=ws,
    resolved=resolved, review_payloads=prepared.scope.review_payloads,
)
model = str(getattr(resolved, "strong_model", "") or getattr(resolved, "fast_model", "") or "")
print("=== calling _adjudicate_evidence_graph (live judge) ===", flush=True)
reviewed = adapter._adjudicate_evidence_graph(
    graph, model=model, resolved=resolved, query=prompt, lang="zh",
    prompt_version="repro", conversation_id=CONV, built_from_turn=False,
)
if reviewed is None:
    print("reviewed graph is None", flush=True)
    sys.exit(0)
for c in reviewed.claims:
    print("CLAIM", c.claim_id[-16:], "status:", c.status, "body_eligible:", c.body_eligible, flush=True)
for v in reviewed.verifications:
    vid = v.get("verification_id") if isinstance(v, dict) else getattr(v, "verification_id", "")
    layers = v.get("layers") if isinstance(v, dict) else getattr(v, "layers", {})
    brief = {}
    for name, layer in (layers or {}).items():
        ld = layer if isinstance(layer, dict) else getattr(layer, "__dict__", {})
        brief[name] = (ld.get("execution_status"), ld.get("verdict"), str(ld.get("limitation") or ld.get("limitations") or "")[:160])
    print("VER", str(vid)[-16:], json.dumps(brief, ensure_ascii=False)[:700], flush=True)
print("review cost entries:", len(adapter._review_cost_entries), flush=True)
runtime.shutdown()