"""复核复现 v2：从 041 trace 重建真实复核输入（保真）。

v1 用 L5.1 落库图（observation 边 payload 为空 → 读证据失败，复现失真）。
v2 从 trace 的 observed 事件取原始信封重建 observation，从 finished 事件取
工具 result 重建 review_payloads（obs_id → payload），再走生产复核路径。
打印：judge 构建条件、每命题 input_complete/read_errors、复核后四层记录。
"""
import json, sys
from panoptes.cli import _cli_platform
from panoptes.agent import agent_runtime as ar
from panoptes.agent import run_events
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.agent.session.service import InvestigationSession
from panoptes.agent.session.invocation import ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.graph_builder import observation_from_envelope
from panoptes.evidence import store as evidence_store

INV = "inv_8bbfefaca4a22c458bd6c937"
CONV = "c_bf9849c5868001f3"
VID = "v_ad513849a90068e0"
TRC = "trc_69d2bb5dda46db1d0efd69a7"

settings, db, box, user, tenant = _cli_platform()
tid, uid = user["tenant_id"], user["id"]
rows = db.query("SELECT text FROM messages WHERE conversation_id=? AND tenant_id=? AND user_id=? AND role='user' ORDER BY created_at LIMIT 1", (CONV, tid, uid))
prompt = rows[0]["text"]

store = InvestigationSessionStore(db, tenant_id=tid, user_id=uid)
ws = store.current_working_set(INV)
graph = evidence_store.EvidenceGraphStore(db, tenant_id=tid, user_id=uid).load_graph(INV)

# --- rebuild observations from trace observed envelopes ---
events = run_events.read_trace(db, tid, uid, TRC, limit=2000)
envelopes = []
for ev in events:
    if ev["event_type"] == "observed":
        envelopes.extend(ev["payload"].get("observations") or [])
print("trace envelopes:", len(envelopes), flush=True)
fresh_obs = []
for env in envelopes:
    obs = observation_from_envelope(env, investigation_id=INV, tenant_id=tid, user_id=uid)
    if obs is not None:
        fresh_obs.append(obs)
print("rebuilt observations:", len(fresh_obs), flush=True)
o0 = fresh_obs[0] if fresh_obs else None
if o0:
    print("obs0:", o0.observation_id, "artifact_refs:", len(o0.raw_artifact_refs),
          "content_hash:", str(o0.content_hash)[:24], "fields keys:", list((o0.payload.fields or {}).keys())[:8], flush=True)
# replace graph observations (keep claims/citations)
graph.observations = list(fresh_obs)

# --- rebuild review_payloads from finished results ---
review_payloads = {}
for ev in events:
    if ev["event_type"] == "finished":
        p = ev["payload"]
        result = p.get("result")
        refs = p.get("evidence_refs") or []
        if isinstance(result, dict):
            for ref in refs:
                oid = str(ref.get("id") or "")
                if oid:
                    review_payloads[oid] = result
print("review_payloads entries:", len(review_payloads), flush=True)

led = InvestigationSession._restore_ledger(ws.budget_ledger)
led.status = "active"
runtime = ar.PanoptesAgentRuntime(settings)
prepared = runtime._prepare(
    db, settings, box, tenant_id=tid, user_id=uid, profile_id="",
    lang="zh", text=prompt, history=[],
    context={"pack": "", "reasoning": "auto", "effort": "max", "video_ids": [VID], "video_id": VID},
    conversation_id=CONV,
)
resolved = prepared.resolved
wrapper = ToolInvocationWrapper(
    db, tenant_id=tid, user_id=uid, trace_id=TRC, run_id=ws.trace_cursor.run_id,
    turn_id="turn_repro2", investigation_id=INV, tools=[], ledger=led, config_hash="repro2",
)
adapter = SessionRuntimeAdapter(
    runtime, invocations=wrapper, working_set=ws, resolved=resolved,
    review_payloads=review_payloads,
)

# --- diagnose input completeness for the first head claim ---
from panoptes.agent.session.graph_builder import _TurnScopedEvidenceResolver
from panoptes.eval.investigation.review import build_content_review_input
heads = [c for c in graph.claims if c.claim_id in set(graph.head_claim_ids or ())]
print("head claims:", len(heads), flush=True)
if heads:
    c0 = heads[0]
    resolver = _TurnScopedEvidenceResolver(tenant_id=tid, user_id=uid, graph=graph,
                                           coverage_cube=ws.coverage_cube, raw_payloads=review_payloads)
    cits = [cit for cit in graph.citations if cit.citation_id in set(c0.citation_ids)]
    from panoptes.agent.session.verify import ProducerIdentity
    import hashlib
    seed = json.dumps({"investigation_id": INV, "run_id": ws.trace_cursor.run_id, "conversation_id": CONV, "query": prompt}, ensure_ascii=False, sort_keys=True)
    producer = ProducerIdentity(provider_id="panoptes.session", model_id=str(getattr(resolved,"fast_model","") or ""),
                                prompt_id="session.react@1", context_hash="sha256:"+hashlib.sha256(seed.encode()).hexdigest(),
                                method_id="session.react.turn")
    # citation resolution path used by verify_claim: resolve via resolver
    from panoptes.agent.session import verify as verify_mod
    resolved_cits = []
    for cit in cits:
        try:
            rc = verify_mod.resolve_citation(cit, resolver, tenant_id=tid, user_id=uid) if hasattr(verify_mod, "resolve_citation") else None
        except Exception as exc:
            rc = None
            print("citation resolve err:", type(exc).__name__, str(exc)[:120], flush=True)
        resolved_cits.append(rc)
    print("citation resolve helper present:", hasattr(verify_mod, "resolve_citation"), flush=True)
    read = resolver.read_evidence(tenant_id=tid, user_id=uid, evidence_id=c0.evidence_ids[0]) if c0.evidence_ids else None
    print("first evidence read:", None if read is None else {k: str(v)[:60] for k,v in read.items() if k!="content"}, flush=True)
    if read is None and c0.evidence_ids:
        oid = c0.evidence_ids[0]
        obs = next((o for o in graph.observations if o.observation_id==oid), None)
        print("  obs present:", obs is not None, flush=True)
        if obs:
            print("  artifact_refs:", len(obs.raw_artifact_refs), "hash:", str(obs.content_hash)[:20],
                  "payload fields:", list((obs.payload.fields or {}).keys())[:6],
                  "raw_payload present:", oid in review_payloads, flush=True)

model = str(getattr(resolved, "strong_model", "") or getattr(resolved, "fast_model", "") or "")
print("=== adjudicate (live) ===", flush=True)
reviewed = adapter._adjudicate_evidence_graph(
    graph, model=model, resolved=resolved, query=prompt, lang="zh",
    prompt_version="repro2", conversation_id=CONV, built_from_turn=False,
)
for c in reviewed.claims:
    if c.claim_id in set(reviewed.head_claim_ids or ()):
        print("HEAD", c.claim_id[-16:], "status:", c.status, "body_eligible:", c.body_eligible, flush=True)
for v in reviewed.verifications[-6:]:
    d = v if isinstance(v, dict) else v.model_dump(mode="json")
    keep = {k: d.get(k) for k in ("verification_id","after_status","body_eligible","citations_accessible","evidence_supports_claim")}
    formal = d.get("formal") or {}
    content = d.get("content") or {}
    keep["formal"] = (formal.get("execution_status"), formal.get("verdict"), str(formal.get("limitations"))[:200])
    keep["content"] = (content.get("execution_status"), content.get("verdict"), str(content.get("limitations") or content.get("limitation"))[:200])
    print("VER", json.dumps(keep, ensure_ascii=False)[:800], flush=True)
print("review cost entries:", len(adapter._review_cost_entries), flush=True)
runtime.shutdown()