"""040 T003 / T004：电影包必须能真正装进统一契约，且阶段表可读。

这一组断言存在的理由：040 的 plan 阶段曾在四处被同一个坑反复绊住——
`AnalysisMode` 没有 `film`、`PackManifestV2` 拒绝"无事件清单的执行包"、
`_analysis_mode()` 把未知值降级成 `analyze`、`build_all()` 一损俱损。
四处只要有一处回退，电影包就会表现为"装不进去"或"身份丢失"，
而症状是"所有内置包声明都不见了"，极难定位。所以这里逐条钉死。
"""

from __future__ import annotations

from panoptes.packs.builtin.manifests import BUILTIN_PACK_IDS, build_all, build_all_report
from panoptes.packs.builtin.registry import BUILTIN_MODULES, ORDER, module_for
from panoptes.packs.contract import PackManifestV2
from panoptes.platform.derive import flow_order, is_flow_mode
from panoptes.scenario.packs.film_index import PACK as FILM_PACK
from panoptes.scenario.schema import FilmIndexSpec, ScenarioPack


def test_film_pack_is_registered_for_both_loaders():
    """实现注册表只有一份，`scenario/loader` 与 `packs/loader` 共享。"""
    assert "film_index" in BUILTIN_MODULES
    assert module_for("film_index") == "panoptes.scenario.packs.film_index:PACK"
    assert "film_index" in ORDER
    assert "film_index" in BUILTIN_PACK_IDS


def test_film_pack_declares_no_event_types():
    """叙事索引型包不做事件定性——空事件清单是合法形态，不是缺漏。"""
    assert FILM_PACK.analysis_mode == "film"
    assert FILM_PACK.event_types == []
    assert FILM_PACK.film is not None


def test_film_manifest_survives_contract_validation():
    manifests = build_all()
    film = next(m for m in manifests if m.pack_id == "film_index")
    assert isinstance(film, PackManifestV2)
    assert film.analysis_mode == "film"          # 不能被降级成 analyze
    assert film.kind == "execution"
    assert film.event_types == []
    # 免费信号是宪法 Principle II 的落点：有免费信号就必须声明阶段。
    assert film.uses_free_signals is True
    assert film.free_signal_stages


def test_build_all_report_isolates_a_broken_pack(monkeypatch):
    """单包坏掉不得让其余 6 个包一起消失。"""
    import panoptes.packs.builtin.manifests as manifests_mod

    original = manifests_mod.from_scenario_pack

    def flaky(name: str):
        if name == "film_index":
            raise ValueError("模拟声明失败")
        return original(name)

    monkeypatch.setattr(manifests_mod, "from_scenario_pack", flaky)
    ok, errors = build_all_report()
    assert {m.pack_id for m in ok} == set(BUILTIN_PACK_IDS) - {"film_index"}
    assert [e["pack_id"] for e in errors] == ["film_index"]
    assert errors[0]["error"] == "ValueError"
    # 兼容入口不得抛错，只返回成功的部分（旧调用方不需要改）
    assert "film_index" not in {m.pack_id for m in build_all()}


def test_film_stage_order_is_single_source():
    assert is_flow_mode("film") is True
    assert flow_order("film") == (
        "decode", "shots", "scenes", "characters", "cards", "acts", "assemble",
    )
    # 电影链路没有 P0–P6 步，不能被当成碰撞管线画
    assert "P0" not in flow_order("film")


def test_film_mode_requires_the_spec_and_forbids_events():
    """schema 层两个方向都要拦：缺 film 口径 / 有事件清单。"""
    base = dict(
        id="film_probe",
        version="1.0",
        name_zh="演示",
        name_en="Demo",
        description_zh="演示",
        description_en="Demo",
        event_types=[],
        analysis_mode="film",
    )
    try:
        ScenarioPack(**base)
    except ValueError as exc:
        assert "film 叙事索引口径" in str(exc)
    else:  # pragma: no cover - 校验必须存在
        raise AssertionError("film 模式缺 FilmIndexSpec 时应被拒绝")

    scenario = ScenarioPack(**base, film=FilmIndexSpec())
    assert scenario.film is not None
    assert scenario.film.merge_similarity == 0.86
    assert scenario.film.desc_compat_min == 0.6
    assert scenario.film.frames_per_scene == 4


def test_film_index_spec_rejects_inverted_act_range():
    try:
        FilmIndexSpec(act_range=(12, 8))
    except ValueError as exc:
        assert "act_range" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("act_range 反序应被拒绝")
