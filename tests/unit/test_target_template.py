"""T046：目标模板登记与候选匹配（033 FR-029/030/031）。

测的不是"像不像"（没有真实标注集，也不该在这里宣称识别率），而是三件可证伪的事：

1. **登记齐全**：来源 / 外观特征 / 向量 / 建立时间 / 置信 / 属性，且缺少编码器
   或图片不可读时给**结构化 unavailable**（不是空模板，也不是空结果）；
2. **只给候选**：`match()` 的分数是余弦，每个结果都带 `candidate_only`，
   措辞不得断言"就是它"（`identity_claim=False`）；
3. **空结果 ≠ 不存在**：没候选 → `not_found_in_range` + 已检索范围/方式/密度/放宽项；
   没索引 → `unavailable`。用 fake embedder 注入可控向量，不加载真实权重。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from panoptes.agent.tools.target import (
    DEFAULT_THRESHOLD,
    MATCH_METHOD,
    REASON_LABELS,
    TargetTemplate,
    reason_text,
)

CJK = re.compile(r"[\u4e00-\u9fff]")


class FakeTextEmbedder:
    """确定性文本编码器（3 维），用于验证口径而不是模型质量。"""

    profile_id = "fake_text"
    revision = "r1"
    semantic = True

    def __init__(self, vector: list[float] | None = None, error: Exception | None = None):
        self._vector = [1.0, 0.0, 0.0] if vector is None else list(vector)
        self._error = error

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if self._error is not None:
            raise self._error
        return [list(self._vector) for _ in texts]


class FakeImageEmbedder(FakeTextEmbedder):
    """可编码图像的 fake；`vectors` 给每帧的向量（按可读帧顺序切片）。"""

    def __init__(self, vectors: list[list[float]] | None = None,
                 error: Exception | None = None):
        super().__init__(error=error)
        self._image_vectors = vectors

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        if self._error is not None:
            raise self._error
        if self._image_vectors is None:
            return [[1.0, 0.0, 0.0] for _ in paths]
        return [list(item) for item in self._image_vectors[: len(paths)]]


class LexicalEmbedder:
    """仿 `StubEmbedder`：有向量但不是语义空间。"""

    profile_id = "stub_text_v1"
    revision = "local-v1"
    semantic = False

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0] for _ in texts]


class BrokenEmbedder:
    profile_id = "broken"
    revision = "r0"
    semantic = True

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedder exploded")


def make_image(tmp_path: Path, name: str = "clue.png") -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake-image-bytes-not-decoded")
    return path


def make_template(vector: tuple[float, ...] = (1.0, 0.0, 0.0), **overrides) -> TargetTemplate:
    data = {
        "template_id": "tmpl_test",
        "source": "text",
        "source_ref": "白色 MPV",
        "vector": vector,
        "created_at": "2026-11-10T00:00:00Z",
        "confidence": 0.5,
        "features": ("白色", "MPV"),
        "attributes": {"color": "white"},
        "embedder_profile": "fake_text@r1",
        "status": "ready",
        "reason_code": "",
    }
    data.update(overrides)
    return TargetTemplate(**data)


# ---------------------------------------------------------------------------
# 登记（FR-029）
# ---------------------------------------------------------------------------
def test_from_text_records_source_vector_time_and_confidence() -> None:
    template = TargetTemplate.from_text(
        "白色 MPV", embedder=FakeTextEmbedder(), template_id="tmpl_a",
        created_at="2026-11-10T00:00:00Z", features=("白色",), attributes={"color": "white"})

    assert template.status == "ready"
    assert template.source == "text"
    assert template.source_ref == "白色 MPV"
    assert template.vector == (1.0, 0.0, 0.0)  # L2 归一
    assert template.created_at == "2026-11-10T00:00:00Z"
    assert template.confidence == pytest.approx(0.5)  # 文字线索的启发式先验
    assert template.features == ("白色",)
    assert template.attributes == {"color": "white"}
    assert template.embedder_profile == "fake_text@r1"
    assert template.reason_code == ""


def test_template_defaults_are_explicit_priors_not_probabilities() -> None:
    template = TargetTemplate.from_text("一个人", embedder=FakeTextEmbedder())
    assert template.template_id.startswith("tmpl_")
    assert template.created_at.endswith("Z") and len(template.created_at) == 20
    assert template.to_dict()["confidence_kind"] == "heuristic_prior"


def test_from_text_requires_text() -> None:
    with pytest.raises(ValueError, match="text"):
        TargetTemplate.from_text("   ", embedder=FakeTextEmbedder())


def test_missing_embedder_is_structured_unavailable() -> None:
    template = TargetTemplate.from_text("白色 MPV")
    assert template.status == "unavailable"
    assert template.reason_code == "embedder_not_configured"
    assert template.vector == ()
    assert "编码器" in template.explain("zh")["reason"]
    assert "embedder" in template.explain("en")["reason"]

    report = template.match([{"candidate_id": "c1", "vector": [1.0, 0.0, 0.0]}])
    assert report["verdict"] == "unavailable"
    assert report["unavailable"]["reason_code"] == "embedder_not_configured"
    assert report["matches"] == []
    assert report["identity_claim"] is False
    assert "没有出现" in report["claim_zh"]
    assert "evidence of absence" in report["claim_en"]


def test_lexical_embedder_is_degraded_and_says_why() -> None:
    template = TargetTemplate.from_text("白色 MPV", embedder=LexicalEmbedder())
    assert template.status == "degraded"
    assert template.reason_code == "embedder_not_semantic"
    assert template.vector == (1.0, 0.0, 0.0)

    report = template.match([{"candidate_id": "c1", "vector": [1.0, 0.0, 0.0]}])
    assert report["template_status"] == "degraded"
    assert any("降级空间" in item for item in report["limits_zh"])
    assert any("degraded space" in item for item in report["limits_en"])
    assert report["verdict"] == "candidates"


def test_embedder_failure_is_unavailable_with_error_type() -> None:
    template = TargetTemplate.from_text("白色 MPV", embedder=BrokenEmbedder())
    assert template.status == "unavailable"
    assert template.reason_code == "embedder_failed"
    assert template.attributes["embedder_error"] == "RuntimeError"
    assert template.embedder_profile == "broken@r0"


def test_from_image_checks_readability_and_modality(tmp_path: Path) -> None:
    image = make_image(tmp_path)
    template = TargetTemplate.from_image(image, embedder=FakeImageEmbedder())
    assert template.status == "ready"
    assert template.source == "image"
    assert template.source_ref == str(image)
    assert template.vector == (1.0, 0.0, 0.0)

    missing = TargetTemplate.from_image(tmp_path / "nope.png", embedder=FakeImageEmbedder())
    assert missing.reason_code == "image_not_found"

    unsupported = TargetTemplate.from_image(image, embedder=FakeTextEmbedder())
    assert unsupported.reason_code == "image_embedding_unsupported"

    unconfigured = TargetTemplate.from_image(image)
    assert unconfigured.reason_code == "embedder_not_configured"


def test_from_clip_averages_frames_and_keeps_bookkeeping(tmp_path: Path) -> None:
    first = make_image(tmp_path, "f1.png")
    second = make_image(tmp_path, "f2.png")
    embedder = FakeImageEmbedder(vectors=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    template = TargetTemplate.from_clip([first, second], embedder=embedder, clip_ref="clip:1-2s")

    assert template.status == "ready"
    assert template.source == "clip"
    assert template.source_ref == "clip:1-2s"
    # 均值后 L2 归一，不直接拿两帧相加当向量
    assert template.vector == pytest.approx((2 ** -0.5, 2 ** -0.5, 0.0))
    assert template.attributes["frame_count"] == 2

    assert TargetTemplate.from_clip([], embedder=embedder).reason_code == "clip_has_no_frames"
    assert TargetTemplate.from_clip([tmp_path / "x.png"], embedder=embedder).reason_code == "image_not_found"

    partial = TargetTemplate.from_clip([first, tmp_path / "gone.png"], embedder=embedder)
    assert partial.status == "ready"
    assert partial.attributes["frame_count"] == 1
    assert partial.attributes["missing_frames"] == 1


# ---------------------------------------------------------------------------
# 严格校验与序列化
# ---------------------------------------------------------------------------
def test_roundtrip_preserves_template() -> None:
    template = make_template()
    data = template.to_dict()
    assert isinstance(data["vector"], list)
    assert data["attributes"] == {"color": "white"}
    assert TargetTemplate.from_dict(data) == template


def test_strict_validation_rejects_inconsistent_templates() -> None:
    with pytest.raises(ValueError, match="source"):
        make_template(source="audio")
    with pytest.raises(ValueError, match="confidence"):
        make_template(confidence=1.5)
    with pytest.raises(ValueError, match="status"):
        make_template(status="mystery")
    with pytest.raises(ValueError, match="向量"):
        make_template(vector=(), source="image")
    with pytest.raises(ValueError, match="reason_code"):
        make_template(status="unavailable", reason_code="", vector=())
    with pytest.raises(ValueError, match="不得携带"):
        make_template(status="unavailable", reason_code="index_not_built", vector=(1.0, 0.0, 0.0))
    with pytest.raises(ValueError, match="reason_code"):
        make_template(status="degraded", reason_code="")


def test_from_dict_requires_a_usable_vector_for_available_templates() -> None:
    data = make_template().to_dict()
    data["vector"] = []
    with pytest.raises(ValueError, match="向量"):
        TargetTemplate.from_dict(data)


# ---------------------------------------------------------------------------
# 匹配（FR-030/031）
# ---------------------------------------------------------------------------
def test_match_ranks_candidates_with_scores_and_reasons() -> None:
    template = make_template()
    report = template.match([
        {"candidate_id": "c-low", "vector": [0.6, 0.8, 0.0], "attributes": {"color": "white"}},
        {"candidate_id": "c-best", "vector": [1.0, 0.0, 0.0], "attributes": {"color": "white"}},
        {"candidate_id": "c-conflict", "vector": [0.9, 0.1, 0.0], "attributes": {"color": "black"}},
    ], t_range=(0.0, 12.0), density_fps=2.0)

    assert report["verdict"] == "candidates"
    assert [row["candidate_id"] for row in report["matches"]] == ["c-best", "c-conflict"]
    assert report["matches"][0]["score"] == pytest.approx(1.0)
    assert report["matches"][0]["score_kind"] == "cosine_similarity"
    assert report["matches"][0]["attribute_hits"] == [{"key": "color", "value": "white"}]
    assert report["matches"][1]["attribute_misses"] == [
        {"key": "color", "expected": "white", "actual": "black"}
    ]
    assert any("属性一致" in item for item in report["matches"][0]["reasons_zh"])
    assert any("matching attributes" in item for item in report["matches"][0]["reasons_en"])
    # 英文理由里不能混中文（双语完备）
    assert not any(CJK.search(item) for item in report["matches"][0]["reasons_en"])
    assert report["searched"]["candidates"] == 3
    assert report["searched"]["scored"] == 3
    assert report["searched"]["method"] == MATCH_METHOD
    assert report["searched"]["density_fps"] == pytest.approx(2.0)


def test_match_never_claims_identity() -> None:
    report = make_template().match([{"candidate_id": "c1", "vector": [1.0, 0.0, 0.0]}])
    assert report["candidate_only"] is True
    assert report["identity_claim"] is False
    for row in report["matches"]:
        assert row["candidate_only"] is True
        assert row["assertion"] == "candidate_only"
    assert "候选" in report["claim_zh"]
    assert "不能据此断言" in report["claim_zh"]
    assert "not an identity claim" in report["claim_en"]
    assert report["limits_zh"]


def test_match_is_deterministic_and_top_k_bound() -> None:
    tied = [{"candidate_id": cid, "vector": [1.0, 0.0, 0.0]} for cid in ("c4", "c2", "c3", "c1")]
    template = make_template()
    forward = template.match(tied, top_k=2)
    backward = template.match(list(reversed(tied)), top_k=2)
    assert forward["matches"] == backward["matches"]
    assert [row["candidate_id"] for row in forward["matches"]] == ["c1", "c2"]


def test_match_below_threshold_is_not_found_not_absence() -> None:
    report = make_template().match([
        {"candidate_id": "c1", "vector": [0.5, 0.866, 0.0]},
    ], t_range=(3.0, 9.0), density_fps=1.0)

    assert report["verdict"] == "not_found_in_range"
    assert report["matches"] == []
    assert report["searched"]["scored"] == 1
    assert "未找到 ≠ 没有出现" in report["claim_zh"]
    assert "not the same as absent" in report["claim_en"]
    assert report["relaxations_zh"] and report["relaxations_en"]
    assert "3.00-9.00s" in report["claim_zh"]


def test_match_without_candidates_reports_the_searched_scope() -> None:
    report = make_template().match([], t_range=(0.0, 5.0), density_fps=2.0)
    assert report["verdict"] == "not_found_in_range"
    assert report["searched"] == {
        "t_start": 0.0, "t_end": 5.0, "method": MATCH_METHOD,
        "density_fps": 2.0, "candidates": 0, "scored": 0, "unscorable": 0,
    }
    assert "已给候选 0 条" in report["claim_zh"]
    assert "0 candidate(s) given" in report["claim_en"]


def test_match_without_index_is_unavailable_not_absence() -> None:
    report = make_template().match(
        [{"candidate_id": "c1", "vector": [1.0, 0.0, 0.0]}], index_available=False)
    assert report["verdict"] == "unavailable"
    assert report["unavailable"]["reason_code"] == "index_not_built"
    assert "未检索 ≠ 没有出现" in report["unavailable"]["reason_zh"]
    assert "not searched is not the same as absent" in report["unavailable"]["reason_en"]
    assert report["matches"] == []


def test_match_counts_unscorable_candidates_instead_of_zero_scores() -> None:
    report = make_template().match([
        {"vector": [1.0, 0.0, 0.0]},                              # 缺 id
        {"candidate_id": "c-novec"},                              # 缺向量
        {"candidate_id": "c-dim", "vector": [1.0, 0.0]},          # 维度不符
        {"candidate_id": "c-space", "vector": [1.0, 0.0, 0.0],
         "embedder_profile": "other_space@v2"},                   # 空间不符
        {"candidate_id": "c-ok", "vector": [1.0, 0.0, 0.0]},
    ])
    assert report["verdict"] == "candidates"
    assert [row["candidate_id"] for row in report["matches"]] == ["c-ok"]
    assert report["unscorable_reasons"] == {
        "candidate_without_id": 1,
        "candidate_vector_missing": 1,
        "vector_dimension_mismatch": 1,
        "vector_space_mismatch": 1,
    }
    assert report["searched"]["unscorable"] == 4
    assert report["searched"]["scored"] == 1


def test_match_all_unscorable_is_unavailable() -> None:
    report = make_template().match([{"candidate_id": "c1"}])
    assert report["verdict"] == "unavailable"
    assert report["unavailable"]["reason_code"] == "candidate_vector_missing"
    assert "不相似" in report["claim_zh"]


def test_match_attributes_are_case_insensitive() -> None:
    template = make_template(attributes={"color": "White"})
    report = template.match([
        {"candidate_id": "c1", "vector": [1.0, 0.0, 0.0], "attributes": {"color": "white"}},
    ])
    assert report["matches"][0]["attribute_hits"] == [{"key": "color", "value": "white"}]
    assert report["matches"][0]["attribute_misses"] == []


def test_match_validates_arguments() -> None:
    template = make_template()
    with pytest.raises(ValueError, match="top_k"):
        template.match([], top_k=0)
    with pytest.raises(ValueError, match="threshold"):
        template.match([], threshold=1.5)
    with pytest.raises(ValueError, match="density_fps"):
        template.match([], density_fps=0.0)
    with pytest.raises(ValueError, match="t_range"):
        template.match([], t_range=(5.0, 1.0))
    with pytest.raises(ValueError, match="候选"):
        template.match(["not-a-mapping"])


def test_reason_labels_are_bilingual_and_closed() -> None:
    for code, (zh, en) in REASON_LABELS.items():
        assert zh and en and zh != en, code
    assert reason_text("index_not_built", "zh") == REASON_LABELS["index_not_built"][0]
    assert reason_text("index_not_built", "en") == REASON_LABELS["index_not_built"][1]
    assert reason_text("not_a_code") == "not_a_code"


def test_public_match_constant_is_versioned() -> None:
    assert MATCH_METHOD == "template_cosine_v1"
    assert 0.0 < DEFAULT_THRESHOLD < 1.0
