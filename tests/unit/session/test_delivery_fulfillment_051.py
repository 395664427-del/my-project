"""051 L2.1/T016：交付解析 + 履行校验的离线机制测试。

覆盖结构性必降级的修复（050/validation.md §5.4）：
- 含良构 markdown 表格的答案 + required list 交付 → 物化真实 scoped 产物 →
  DeliveryValidator 校验 → delivered（artifact_refs 非空、五项 validation 全 True），
  StopPolicy 不再报 required_delivery_incomplete；
- 缺表/缺报告/无物化能力/物化失败 → 诚实 missing（双语 reason + alternative），
  绝不静默 pending，绝不空 refs 置 delivered（冻结契约）；
- 物化产物可被重新校验与下载授权（scoped、sha256 一致、跨用户同形 404）；
- 解析保守（P3）：Table 1/2 → 具体交付项；弱匹配退回 answer-only；
- runtime 钩子经既有 _runtime_updates → service CAS → StopPolicy 路径生效。

全部离线：真实临时文件 + LocalStorage + SQLite，不调用模型/网关。
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from panoptes.agent import core
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    RequiredEvidence,
    Reason,
)
from panoptes.agent.session.delivery import (
    ArtifactRecord,
    DeliveryIncompleteError,
    DeliveryNotFound,
    DeliveryValidator,
    LocalArtifactResolver,
)
from panoptes.agent.session.fulfillment import (
    InlineDeliveryFulfiller,
    extract_markdown_tables,
    extract_report_sections,
    has_structured_report,
)
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import (
    Compression,
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.agent.session.stop import StopPolicy
from panoptes.platform.db import Database
from panoptes.platform.session_delivery import (
    SessionDeliveryMaterializer,
    StorageObjectResolver,
)
from panoptes.platform.storage import LocalStorage

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
T = "tenant_051"
U = "user_051"
INV = "inv_051"

ANSWER_TABLE = """结论先行：两次疑似接触。

| 时间 | 事件 | 证据 |
| --- | --- | --- |
| 4.33s | 疑似接触 | obs_1 |
| 17.5s | 间隙趋零 | obs_2 |

以上为窗口级观察，不是全片结论。
"""

ANSWER_NAMED_TABLES = """## 结论

**Table 1: Event timeline**

| time | event |
| --- | --- |
| 4.33s | contact |

表 2（汇总）如下：

| 指标 | 数值 |
| --- | --- |
| 事件数 | 2 |
"""

ANSWER_REPORT = """# 调查报告

## 结论
两次疑似接触（4.33s / 17.5s），均为窗口级观察，需要人工复核；不构成已确认事故。

## 证据与覆盖
细看窗口 4.0–6.0s 与 16.0–19.0s，共 24 帧；测量最小间隙 0.0px（未标定，遮挡也会为 0）。

## 已知局限
未看区间 6.0–16.0s 如实列出；未看不是缺席证据。
"""

ANSWER_NO_TABLE = "纯文字答案：观察到两次疑似接触，但没有输出任何表格或结构化报告。"


def _text(zh: str = "文本", en: str = "Text") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "reason") -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"))


def _pending_item(
    delivery_id: str = "del_list",
    kind: str = "list",
    *,
    requirement: str = "required",
    title_zh: str = "清单",
    title_en: str = "List",
    status: str = "pending",
) -> DeliveryItem:
    return DeliveryItem(
        delivery_id=delivery_id,
        kind=kind,
        requirement=requirement,
        title=_text(title_zh, title_en),
        status=status,
        requested_claim_ids=(),
        artifact_refs=(),
        validation=DeliveryValidation(
            exists=False,
            schema_valid=False,
            content_valid=False,
            references_valid=False,
            bilingual_valid=False,
            checked_at=None,
            error_codes=("delivery_not_ready",),
        ),
        missing_reason=_reason("artifact_unavailable") if status == "missing" else None,
        alternatives=(),
        created_at=NOW,
        updated_at=NOW,
    )


def _state(*items: DeliveryItem, status: str = "pending") -> DeliveryState:
    return DeliveryState(
        delivery_state_id="ds_051_r1",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        contract_revision=1,
        items=items or (_pending_item(),),
        status=status,
    )


def _local_materialize(root: Path):
    """Offline stand-in for the platform materializer: real scoped files on disk."""

    def materialize(*, investigation_id, run_id, delivery_id, kind, content_type, data):
        ext = ".md" if content_type == "text/markdown" else ".json"
        digest = hashlib.sha256(data).hexdigest()
        key = (
            f"tasks/{T}/{U}/{investigation_id}/deliveries/"
            f"{delivery_id}_{digest[:12]}{ext}"
        )
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        moment = datetime.now(UTC)
        return ArtifactRecord(
            artifact_id=f"art_{digest[:16]}",
            tenant_id=T,
            user_id=U,
            kind=kind,
            object_key=key,
            sha256=digest,
            content_type=content_type,
            size_bytes=len(data),
            download_ref=(
                f"/api/investigation-sessions/{investigation_id}"
                f"/deliveries/{delivery_id}/artifacts/art_{digest[:16]}/content"
            ),
            created_at=moment,
            updated_at=moment,
        )

    return materialize


def _fulfiller(root: Path, **kwargs) -> InlineDeliveryFulfiller:
    defaults = dict(
        root=root,
        tenant_id=T,
        user_id=U,
        investigation_id=INV,
        run_id="run_051",
        materialize=_local_materialize(root),
    )
    defaults.update(kwargs)
    return InlineDeliveryFulfiller(**defaults)


def _delivery_codes(state: DeliveryState) -> list[str]:
    decision = StopPolicy().evaluate(
        question_graph=None,
        evidence_graph=None,
        hypothesis_set=None,
        delivery_state=state,
        budget_ledger={"balance_state": "within_limit"},
    )
    return [item.code for item in decision.reasons]


# ---------------------------------------------------------------------------
# 解析：良构表格 / 结构化报告 / 保守交付解析（P3）
# ---------------------------------------------------------------------------


def test_extract_wellformed_table() -> None:
    tables = extract_markdown_tables(ANSWER_TABLE)
    assert len(tables) == 1
    assert tables[0].headers == ("时间", "事件", "证据")
    assert tables[0].rows == (("4.33s", "疑似接触", "obs_1"), ("17.5s", "间隙趋零", "obs_2"))
    assert tables[0].as_row_dicts()[0]["时间"] == "4.33s"


@pytest.mark.parametrize("bad", [
    "| a | b |\n| 1 | 2 |",                      # 缺分隔行
    "| a | b |\n| --- | --- |",                  # 无数据行
    "| a | b |\n| --- | --- |\n| 1 | 2 | 3 |",   # 列数不一致
    "|  | b |\n| --- | --- |\n| 1 | 2 |",        # 表头空列
    "a | b\n--- | ---\n1 | 2",                   # 无管道包围且单列分隔不算（保守）
])
def test_malformed_tables_are_not_deliverables(bad: str) -> None:
    assert extract_markdown_tables(bad) == ()


def test_tables_inside_code_fences_are_examples_not_deliveries() -> None:
    text = "示例：\n```\n| a | b |\n| --- | --- |\n| 1 | 2 |\n```\n正文没有表格。"
    assert extract_markdown_tables(text) == ()


def test_report_sections_gate() -> None:
    assert has_structured_report(ANSWER_REPORT)
    sections = extract_report_sections(ANSWER_REPORT)
    assert [item.heading for item in sections] == ["结论", "证据与覆盖", "已知局限"]
    assert not has_structured_report(ANSWER_NO_TABLE)
    assert not has_structured_report("# 只有一个标题\n\n正文不够两段。")


def test_named_table_requirements_are_concrete() -> None:
    reqs = core._delivery_requirements(
        "请输出 Table 1（事件时间线表）和 Table 2（汇总表），并给出报告",
    )
    lists = [item for item in reqs if item.kind == "list"]
    assert [(item.title.zh, item.title.en) for item in lists] == [
        ("表 1", "Table 1"), ("表 2", "Table 2"),
    ]
    assert len({item.delivery_id for item in lists}) == 2
    assert any(item.kind == "report" for item in reqs)
    zh_reqs = core._delivery_requirements("输出表1和表2")
    assert [item.title.en for item in zh_reqs if item.kind == "list"] == ["Table 1", "Table 2"]


def test_weak_table_mentions_fall_back_to_answer_only() -> None:
    # 裸"列表"/"逐条"是弱匹配（散列表/逐条分析），不造不可履行义务（P3）。
    assert core._delivery_requirements("请用散列表结构逐条分析这段视频") == []
    # 显式清单措辞仍保留通用交付（turn 末由履行器真实校验或诚实 missing）。
    reqs = core._delivery_requirements("给我一个清单")
    assert [(item.kind, item.title.zh) for item in reqs] == [("list", "清单")]
    reqs = core._delivery_requirements("itemized list them as a table")
    assert any(item.kind == "list" for item in reqs)


def test_other_deliverable_parsing_unchanged() -> None:
    reqs = core._delivery_requirements("截图并给出报告")
    assert {item.kind for item in reqs} == {"screenshot", "report"}


# ---------------------------------------------------------------------------
# 履行：delivered 必经真实产物（冻结契约）
# ---------------------------------------------------------------------------


def test_table_answer_fulfills_required_list_to_delivered(tmp_path: Path) -> None:
    state = _state()
    out = _fulfiller(tmp_path).fulfill(state, ANSWER_TABLE)
    item = out.items[0]
    assert item.status == "delivered"
    assert out.status == "complete"
    assert out.revision == state.revision + 1
    assert len(item.artifact_refs) == 2  # markdown + json rows
    checks = item.validation
    assert all((checks.exists, checks.schema_valid, checks.content_valid,
                checks.references_valid, checks.bilingual_valid))
    assert checks.checked_at is not None and checks.error_codes == ()
    assert item.missing_reason is None
    # 真实文件存在且 sha256/size 与登记一致。
    for ref in item.artifact_refs:
        record = LocalArtifactResolver(
            [ArtifactRecord(
                artifact_id=ref.artifact_id, tenant_id=T, user_id=U, kind=ref.kind,
                object_key=_key_for(tmp_path, ref.sha256), sha256=ref.sha256,
                content_type=ref.content_type, size_bytes=ref.size_bytes,
                download_ref=ref.download_ref, created_at=NOW, updated_at=NOW,
            )],
        ).resolve_artifact(tenant_id=T, user_id=U, artifact_id=ref.artifact_id)
        assert record is not None
        data = (tmp_path / record.object_key).read_bytes()
        assert hashlib.sha256(data).hexdigest() == ref.sha256
        assert len(data) == ref.size_bytes
    # 输入状态不被改写（不可变快照纪律）。
    assert state.items[0].status == "pending"


def _key_for(root: Path, sha256: str) -> str:
    for path in root.rglob("*"):
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256:
            return str(path.relative_to(root))
    raise AssertionError(f"no materialized file for {sha256}")


def test_stop_policy_no_longer_reports_required_delivery_incomplete(tmp_path: Path) -> None:
    pending = _state()
    assert "required_delivery_incomplete" in _delivery_codes(pending)
    out = _fulfiller(tmp_path).fulfill(pending, ANSWER_TABLE)
    assert "required_delivery_incomplete" not in _delivery_codes(out)


def test_delivered_with_empty_artifact_refs_is_forbidden() -> None:
    payload = _pending_item().model_dump(mode="python")
    payload.update({
        "status": "delivered",
        "validation": DeliveryValidation(
            exists=True, schema_valid=True, content_valid=True,
            references_valid=True, bilingual_valid=True,
            checked_at=NOW, error_codes=(),
        ),
    })
    with pytest.raises(ValidationError, match="真实 artifact"):
        DeliveryItem.model_validate(payload)


def test_missing_table_declares_bilingual_missing_not_pending(tmp_path: Path) -> None:
    out = _fulfiller(tmp_path).fulfill(_state(), ANSWER_NO_TABLE)
    item = out.items[0]
    assert item.status == "missing"
    assert item.artifact_refs == ()
    assert item.missing_reason is not None
    assert item.missing_reason.code == "inline_table_absent"
    assert item.missing_reason.text.zh.strip() and item.missing_reason.text.en.strip()
    assert item.alternatives and item.alternatives[0].description.zh.strip()
    assert item.alternatives[0].description.en.strip()
    assert out.status == "partial"
    assert "required_delivery_incomplete" in _delivery_codes(out)


def test_named_table_must_match_not_substitute(tmp_path: Path) -> None:
    named = _pending_item("del_table_1", title_zh="表 1", title_en="Table 1")
    fulfiller = _fulfiller(tmp_path)
    # 答案只有未具名表格 → 诚实 missing，不拿别的表冒充。
    out = fulfiller.fulfill(_state(named), ANSWER_TABLE)
    assert out.items[0].status == "missing"
    assert out.items[0].missing_reason.code == "inline_named_table_absent"
    # 答案含 Table 1 / 表 2 具名表格 → 各自匹配交付。
    named2 = _pending_item("del_table_2", title_zh="表 2", title_en="Table 2")
    out2 = fulfiller.fulfill(_state(named, named2), ANSWER_NAMED_TABLES)
    assert [item.status for item in out2.items] == ["delivered", "delivered"]
    assert out2.status == "complete"


def test_report_fulfillment_and_absence(tmp_path: Path) -> None:
    report = _pending_item("del_report", "report", title_zh="报告", title_en="Report")
    fulfiller = _fulfiller(tmp_path)
    out = fulfiller.fulfill(_state(report), ANSWER_REPORT)
    assert out.items[0].status == "delivered"
    assert out.status == "complete"
    out2 = fulfiller.fulfill(_state(report), ANSWER_NO_TABLE)
    assert out2.items[0].status == "missing"
    assert out2.items[0].missing_reason.code == "inline_report_absent"


def test_unwired_materializer_declares_missing_even_with_content(tmp_path: Path) -> None:
    fulfiller = _fulfiller(tmp_path, materialize=None)
    out = fulfiller.fulfill(_state(), ANSWER_TABLE)
    item = out.items[0]
    assert item.status == "missing"
    assert item.missing_reason.code == "delivery_materialization_unavailable"
    assert item.missing_reason.text.zh.strip() and item.missing_reason.text.en.strip()
    assert item.alternatives


def test_materialization_failure_is_honest_missing(tmp_path: Path) -> None:
    def broken(**kwargs):
        raise OSError("disk full")

    out = _fulfiller(tmp_path, materialize=broken).fulfill(_state(), ANSWER_TABLE)
    item = out.items[0]
    assert item.status == "missing"
    assert item.missing_reason.code == "delivery_materialization_failed"
    assert "OSError" in item.missing_reason.text.en
    assert item.alternatives


def test_non_inline_and_terminal_items_are_untouched(tmp_path: Path) -> None:
    screenshot = _pending_item("del_shot", "screenshot", title_zh="截图", title_en="Screenshot")
    optional = _pending_item("del_opt", "list", requirement="optional")
    state = _state(screenshot, optional)
    out = _fulfiller(tmp_path).fulfill(state, ANSWER_TABLE)
    assert out is state  # 无可履行项 → 不产生空 revision
    assert out.items[0].status == "pending"


def test_failed_validation_never_becomes_delivered(tmp_path: Path) -> None:
    # materialize 返回的元数据与真实文件不符（sha 错）→ 校验器诚实判 failed。
    def lying(**kwargs):
        record = _local_materialize(tmp_path)(**kwargs)
        return ArtifactRecord(
            artifact_id=record.artifact_id, tenant_id=record.tenant_id,
            user_id=record.user_id, kind=record.kind, object_key=record.object_key,
            sha256="f" * 64, content_type=record.content_type,
            size_bytes=record.size_bytes, download_ref=record.download_ref,
            created_at=record.created_at, updated_at=record.updated_at,
        )

    out = _fulfiller(tmp_path, materialize=lying).fulfill(_state(), ANSWER_TABLE)
    item = out.items[0]
    assert item.status == "failed"
    assert item.missing_reason is not None
    assert item.missing_reason.text.zh.strip() and item.missing_reason.text.en.strip()
    assert "artifact_hash_mismatch" in item.validation.error_codes


# ---------------------------------------------------------------------------
# 重新校验与下载授权（scoped、sha256 一致、跨用户同形 404）
# ---------------------------------------------------------------------------


def _disk_resolver(root: Path, state: DeliveryState):
    records = []
    for item in state.items:
        for ref in item.artifact_refs:
            records.append(ArtifactRecord(
                artifact_id=ref.artifact_id, tenant_id=T, user_id=U, kind=ref.kind,
                object_key=_key_for(root, ref.sha256), sha256=ref.sha256,
                content_type=ref.content_type, size_bytes=ref.size_bytes,
                download_ref=ref.download_ref, created_at=NOW, updated_at=NOW,
            ))
    return LocalArtifactResolver(records)


def test_delivered_state_revalidates_and_authorizes_download(tmp_path: Path) -> None:
    out = _fulfiller(tmp_path).fulfill(_state(), ANSWER_TABLE)
    validator = DeliveryValidator(root=tmp_path, resolver=_disk_resolver(tmp_path, out))
    revalidated = validator.validate_state(out, tenant_id=T, user_id=U, checked_at=datetime.now(UTC))
    assert revalidated.items[0].status == "delivered"
    ref = out.items[0].artifact_refs[0]
    authorized = validator.authorized_download_ref(
        revalidated, delivery_id="del_list", artifact_id=ref.artifact_id,
        tenant_id=T, user_id=U,
    )
    assert authorized == ref.download_ref
    assert authorized.startswith("/api/investigation-sessions/")


def test_cross_user_download_is_indistinguishable_404(tmp_path: Path) -> None:
    out = _fulfiller(tmp_path).fulfill(_state(), ANSWER_TABLE)
    validator = DeliveryValidator(root=tmp_path, resolver=_disk_resolver(tmp_path, out))
    ref = out.items[0].artifact_refs[0]
    with pytest.raises(DeliveryNotFound):
        validator.authorized_download_ref(
            out, delivery_id="del_list", artifact_id=ref.artifact_id,
            tenant_id=T, user_id="another_user",
        )


def test_tampered_file_fails_revalidation(tmp_path: Path) -> None:
    out = _fulfiller(tmp_path).fulfill(_state(), ANSWER_TABLE)
    resolver = _disk_resolver(tmp_path, out)  # 文件完好时先解析出 object_key
    key = _key_for(tmp_path, out.items[0].artifact_refs[0].sha256)
    (tmp_path / key).write_bytes(b"tampered content")
    validator = DeliveryValidator(root=tmp_path, resolver=resolver)
    with pytest.raises((DeliveryNotFound, DeliveryIncompleteError)):
        validator.authorized_download_ref(
            out, delivery_id="del_list",
            artifact_id=out.items[0].artifact_refs[0].artifact_id,
            tenant_id=T, user_id=U,
        )


# ---------------------------------------------------------------------------
# 平台接线：真实 storage.put + storage_objects 持久注册 + re-resolve
# ---------------------------------------------------------------------------


def test_platform_materializer_registers_persistently(tmp_path: Path) -> None:
    db = Database(tmp_path / "platform.db")
    storage = LocalStorage(tmp_path / "objects")
    materializer = SessionDeliveryMaterializer(
        db, storage, root=tmp_path / "objects", tenant_id=T, user_id=U,
    )
    data = b"| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    record = materializer.materialize(
        investigation_id=INV, run_id="run_051", delivery_id="del_list",
        kind="list", content_type="text/markdown", data=data,
    )
    assert record.object_key.startswith(f"tasks/{T}/{U}/{INV}/deliveries/")
    assert record.sha256 == hashlib.sha256(data).hexdigest()
    assert (tmp_path / "objects" / record.object_key).read_bytes() == data
    # 持久注册：跨"进程"用全新 resolver 从 DB re-resolve，元数据一致。
    resolver = StorageObjectResolver(Database(tmp_path / "platform.db"))
    resolved = resolver.resolve_artifact(tenant_id=T, user_id=U, artifact_id=record.artifact_id)
    assert resolved is not None
    assert resolved.sha256 == record.sha256
    assert resolved.object_key == record.object_key
    assert resolved.download_ref == record.download_ref
    # 完整履行链路：平台物化 + 持久 resolver → delivered → 下载授权。
    fulfiller = InlineDeliveryFulfiller(
        root=tmp_path / "objects", tenant_id=T, user_id=U,
        investigation_id=INV, run_id="run_051",
        materialize=materializer.materialize, resolver=resolver,
    )
    out = fulfiller.fulfill(_state(), ANSWER_TABLE)
    assert out.items[0].status == "delivered"
    validator = DeliveryValidator(root=tmp_path / "objects", resolver=resolver)
    authorized = validator.authorized_download_ref(
        out, delivery_id="del_list",
        artifact_id=out.items[0].artifact_refs[0].artifact_id,
        tenant_id=T, user_id=U,
    )
    assert authorized.startswith("/api/investigation-sessions/")
    # 跨用户/不存在同形 None（调用方映射 404）。
    assert resolver.resolve_artifact(tenant_id=T, user_id="other", artifact_id=record.artifact_id) is None
    assert resolver.resolve_artifact(tenant_id="other", user_id=U, artifact_id=record.artifact_id) is None
    assert resolver.resolve_artifact(tenant_id=T, user_id=U, artifact_id="so_missing") is None


def test_build_inline_delivery_fulfiller_local_and_s3_fallback(tmp_path: Path) -> None:
    from panoptes.agent.agent_runtime import _build_inline_delivery_fulfiller

    db = Database(tmp_path / "wiring.db")
    invocations = SimpleNamespace(tenant_id=T, user_id=U, investigation_id=INV, run_id="run_051")
    local = SimpleNamespace(objects_dir=tmp_path / "objects", storage_backend="local")
    fulfiller = _build_inline_delivery_fulfiller(db, local, invocations)
    assert fulfiller is not None and fulfiller.materialize is not None
    out = fulfiller.fulfill(_state(), ANSWER_TABLE)
    assert out.items[0].status == "delivered"
    # S3 后端（无本地文件根可校验）→ 不物化，诚实 missing，绝不静默 pending。
    s3 = SimpleNamespace(objects_dir=tmp_path / "objects", storage_backend="s3")
    fallback = _build_inline_delivery_fulfiller(db, s3, invocations)
    assert fallback is not None and fallback.materialize is None
    out2 = fallback.fulfill(_state(), ANSWER_TABLE)
    assert out2.items[0].status == "missing"
    assert out2.items[0].missing_reason.code == "delivery_materialization_unavailable"


# ---------------------------------------------------------------------------
# runtime 钩子：_runtime_updates → StopPolicy（service CAS 后重跑的输入）
# ---------------------------------------------------------------------------


def _question_graph(delivery_ids: tuple[str, ...]) -> QuestionGraph:
    node = QuestionNode(
        question_id="q_root",
        parent_id=None,
        text=_text("根问题", "Root question"),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(AcceptanceCriterion(
            criterion_id="crit_answer",
            kind="answer",
            description=_text("回答判据", "Answer criterion"),
            evidence_policy_ref="policy/standard@1",
            expression_ref=None,
        ),),
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",),
            observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=_reason("measurement_not_needed"),
            control_policy_ref=None,
            min_independent_sources=1,
        ),
        delivery_ids=delivery_ids,
        allowed_terminal_states=("satisfied", "falsified"),
        status="pending",
        status_reason=None,
        reopened_from_question_id=None,
        evidence_ids=(),
    )
    return QuestionGraph(
        question_graph_id="qg_051",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        supersedes_graph_id=None,
        root_question_ids=("q_root",),
        questions=(node,),
        status="open",
    )


def _working_set(state: DeliveryState) -> WorkingSet:
    return WorkingSet(
        working_set_id="wrk_051_r1",
        investigation_id=INV,
        tenant_id=T,
        user_id=U,
        revision=1,
        parent_revision=0,
        as_of=NOW,
        created_at=NOW,
        trace_cursor=TraceRef.after_planned(
            trace_id="trace_051", run_id="run_051", last_event_id="evt_1", last_seq=1,
        ),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_051", revision=1),
        question_graph=_question_graph(tuple(item.delivery_id for item in state.items)),
        entity_graph=EntityGraph(
            entity_graph_id="eg_051", investigation_id=INV, revision=1, as_of=NOW,
            status="building", entities=(), tracklets=(), regions=(), timelines=(),
            instances=(), relation_ids=(),
            count_semantics=CountSemantics(
                detection_count=None, unique_tracklet_count=None,
                candidate_entity_count=None, dedupe_policy="not_applied",
                fragmentation_policy="not_applied",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_051", investigation_id=INV, revision=1,
            as_of=NOW, status="open", hypotheses=(), supersedes_set_id=None,
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="eg_ref_051", revision=1, head_claim_ids=()),
        coverage_cube={"investigation_id": INV, "revision": 1},
        budget_ledger={"investigation_id": INV, "revision": 1, "balance_state": "within_limit"},
        delivery_state=state,
        source_joint_state={"sources": (), "selection_reason": None, "conflict_ids": []},
        evidence_unit_refs=(),
        fingerprints=(Fingerprint(
            source_id="src_051", content_hash="abcdefgh", timebase_version="1",
            index_version="none", criteria_version="1", model_profile_id="profile_051",
            tool_versions={"scan": "1"}, prompt_version="1",
        ),),
        invalidations=(),
        compression=Compression(),
        status="current",
    )


def _adapter(state: DeliveryState, fulfiller) -> SessionRuntimeAdapter:
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._runtime_updates = {}
    adapter._delivery_fulfiller = fulfiller
    adapter.invocations = SimpleNamespace(investigation_id=INV)
    adapter.observations = SimpleNamespace(working_set=_working_set(state), writer=None)
    return adapter


def test_runtime_hook_fulfills_and_stop_policy_sees_delivered(tmp_path: Path) -> None:
    adapter = _adapter(_state(), _fulfiller(tmp_path))
    adapter._fulfill_inline_deliveries(answer_text=ANSWER_TABLE)
    updated = adapter._runtime_updates.get("delivery_state")
    assert updated is not None and updated.items[0].status == "delivered"
    effective = adapter._effective_working_set()
    assert effective.delivery_state.items[0].status == "delivered"
    decision = StopPolicy().evaluate_working_set(effective, evidence_graph=None)
    codes = [item.code for item in decision.reasons]
    assert "required_delivery_incomplete" not in codes
    # writer=None 时本地快照同步（与 _satisfy_questions_from_review 同口径）。
    assert adapter.working_set.delivery_state.items[0].status == "delivered"


def test_runtime_hook_without_fulfiller_keeps_legacy_behavior(tmp_path: Path) -> None:
    adapter = _adapter(_state(), None)
    adapter._fulfill_inline_deliveries(answer_text=ANSWER_TABLE)
    assert "delivery_state" not in adapter._runtime_updates
    assert adapter.working_set.delivery_state.items[0].status == "pending"


def test_runtime_hook_failure_never_blocks_answer(tmp_path: Path) -> None:
    class Broken:
        def fulfill(self, *args, **kwargs):
            raise RuntimeError("boom")

    adapter = _adapter(_state(), Broken())
    adapter._fulfill_inline_deliveries(answer_text=ANSWER_TABLE)
    assert "delivery_state" not in adapter._runtime_updates


def test_runtime_hook_missing_answer_is_honest_not_pending(tmp_path: Path) -> None:
    adapter = _adapter(_state(), _fulfiller(tmp_path))
    adapter._fulfill_inline_deliveries(answer_text=ANSWER_NO_TABLE)
    updated = adapter._runtime_updates["delivery_state"]
    assert updated.items[0].status == "missing"
    decision = StopPolicy().evaluate_working_set(
        adapter._effective_working_set(), evidence_graph=None,
    )
    codes = [item.code for item in decision.reasons]
    assert "required_delivery_incomplete" in codes
