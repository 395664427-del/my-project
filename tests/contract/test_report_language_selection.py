"""报告按界面语言取对应版本（P0：产物一次产出中英两版，界面切语言即换版）。

验证三件事：
1. 任务详情按 `Accept-Language` 返回 `report.{lang}.md`，并告诉调用方实际送达的语言；
2. 产物只有一版（旧任务）时**如实回退**，不假装有译文；
3. `report.langs` 只列真实存在的文件，不按"应该有什么"编造。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import repo
from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract

ZH_BODY = "# 视频异常事件分析报告\n\n这是中文版正文。\n"
EN_BODY = "# Video Anomaly Analysis Report\n\nThis is the English body.\n"


def _owner(client: TestClient) -> tuple[str, str]:
    db = client.app.state.db
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    return str(row["tenant_id"]), str(row["id"])


def _pkg_lang(files: dict[str, str]) -> str:
    """产物语言 = `report.md` 那一版的语言（真实管线里 `pkg.lang` 就是这么来的）。"""
    if "report.zh.md" in files:
        return "zh"
    if "report.en.md" in files:
        return "en"
    return "zh"


def _seed(client: TestClient, tmp_path: Path, *, name: str, files: dict[str, str]) -> str:
    db = client.app.state.db
    tenant_id, user_id = _owner(client)
    video = repo.create_video(
        db, tenant_id=tenant_id, user_id=user_id, name=f"{name}.mp4",
        rel_path=f"uploads/{name}.mp4", size_bytes=1,
        probe={"duration_s": 10.0, "fps": 25.0, "n_frames": 250,
               "width": 320, "height": 240})
    task = repo.create_task(
        db, tenant_id=tenant_id, user_id=user_id, video_id=video["id"], mode="analyze",
        concern="", pack="traffic", strictness="normal", lang="zh",
        model_source="user", model_label="x", model_fast="f", model_strong="s")
    run_dir = tmp_path / f"run_{name}"
    run_dir.mkdir()
    for filename, body in files.items():
        (run_dir / filename).write_text(body, encoding="utf-8")
    # 真实任务的产物目录一定有观影包；没有它 _task_payload 会走"还没有产物"分支，
    # 测的就不是报告选版逻辑了。
    (run_dir / "player_package.json").write_text(json.dumps({
        "video": {"uri": f"uploads/{name}.mp4", "duration_s": 10.0, "fps": 25.0,
                  "n_frames": 250, "width": 320, "height": 240},
        "scenario_pack": "traffic@1.0", "lang": _pkg_lang(files), "events": [],
        "generated_at": "2026-11-20T00:00:00+08:00",
    }, ensure_ascii=False), encoding="utf-8")
    repo.update_task(db, task["id"], run_dir=str(run_dir), status="succeeded")
    return str(task["id"])


def _detail(client: TestClient, task_id: str, lang: str) -> dict:
    r = client.get(f"/api/tasks/{task_id}?lang={lang}", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_bilingual_artifact_follows_ui_language(client: TestClient, tmp_path: Path) -> None:
    login_admin(client)
    task_id = _seed(client, tmp_path, name="bil", files={
        "report.md": ZH_BODY, "report.zh.md": ZH_BODY, "report.en.md": EN_BODY,
    })

    zh = _detail(client, task_id, "zh")
    assert zh["report"]["lang"] == "zh"
    assert zh["report"]["md"] == ZH_BODY
    assert sorted(zh["report"]["langs"]) == ["en", "zh"]

    en = _detail(client, task_id, "en")
    assert en["report"]["lang"] == "en"
    assert en["report"]["md"] == EN_BODY


def test_single_language_artifact_falls_back_honestly(client: TestClient,
                                                      tmp_path: Path) -> None:
    """旧产物只有 report.md：两种界面语言都拿到同一份原文，且 langs 为空。

    **不翻译、不假装**——"该产物只有一版"由 UI 如实说明，翻译是用户显式触发的
    另一条兜底通道（/api/translate），不是详情接口偷偷做的事。
    """
    login_admin(client)
    task_id = _seed(client, tmp_path, name="legacy", files={"report.md": ZH_BODY})
    for lang in ("zh", "en"):
        detail = _detail(client, task_id, lang)
        assert detail["report"]["md"] == ZH_BODY
        assert detail["report"]["langs"] == []


def test_langs_lists_only_existing_files(client: TestClient, tmp_path: Path) -> None:
    login_admin(client)
    task_id = _seed(client, tmp_path, name="only_en", files={
        "report.md": EN_BODY, "report.en.md": EN_BODY,
    })
    detail = _detail(client, task_id, "en")
    assert detail["report"]["langs"] == ["en"]
    assert detail["report"]["md"] == EN_BODY
    # 中文界面没有中文版 → 回退到产物语言版，并如实报 lang
    zh = _detail(client, task_id, "zh")
    assert zh["report"]["md"] == EN_BODY
    assert zh["report"]["lang"] in ("", "en")
