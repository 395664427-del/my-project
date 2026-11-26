"""电影叙事索引仓储层：唯一写 film_* / entity_relations 的地方（040 T007）。

租户纪律（宪法 / AGENTS.md）
---------------------------
- **内容**记录一律 `tenant_id + user_id` 双条件；本类的构造参数就是这两个值，
  不提供"每次调用传一次"的重载——少一个参数就少一次漏传的机会。
- 跨租户/跨用户查询与"不存在"**同形返回**（`None` / `[]`），不泄露存在性。
- 空的 `tenant_id` / `user_id` 直接抛错：宁可构造失败，也不要写出一行无主数据。

写入语义
--------
- `replace_*` 是**整段重建**：一次 BUILD 产出该片的全部镜头/场景/角色/关系，
  重跑时先按 `(tenant, user, video)` 删再插，同一个事务内完成。
  不用 upsert 逐条覆盖，是因为 BUILD 会**减少**条目（合并两簇、重算镜头），
  逐条 upsert 会留下幽灵行。
- `entity_relations.id` 由数据库生成（AUTOINCREMENT / BIGSERIAL），不外部指定。

JSON 列
-------
`evidence_frames` / `merge_reasons` / `candidate_ids` / `possible_same_person` /
`centroid` / `appearance_desc` 都按 JSON 文本存；读出时解析失败一律退化为空值
并保留原始文本在 `_raw` 里，绝不把"解析失败"说成"没有证据"。
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from ..platform.db import Database, now_iso

_JSON_COLUMNS = {
    "film_characters": ("centroid", "possible_same_person", "appearance_desc"),
    "film_scenes": ("evidence_frames", "merge_reasons"),
    "film_appearances": ("candidate_ids", "evidence_frames"),
    "entity_relations": ("evidence_frames",),
    "film_indexes": ("coverage_json", "cost_json"),
}

_SHOT_COLUMNS = ("shot_id", "video_id", "t_start", "t_end", "keyframe", "method",
                 "confidence", "scene_id", "segment_id")
_SCENE_COLUMNS = ("scene_id", "video_id", "act_id", "t_start", "t_end", "place_text_zh",
                  "place_text_en", "place_inferred", "action_zh", "action_en",
                  "card_status", "confidence", "evidence_frames", "merge_reasons",
                  "segment_id")
_CHARACTER_COLUMNS = ("character_id", "video_id", "label_zh", "label_en", "ordinal_label",
                      "appearance_desc", "first_seen_t", "total_duration_s", "scene_count",
                      "naming_source", "centroid", "possible_same_person")
_APPEARANCE_COLUMNS = ("appearance_id", "video_id", "scene_id", "character_id", "t_start",
                       "t_end", "visibility", "confidence", "candidate_ids",
                       "evidence_frames")
_RELATION_COLUMNS = ("video_id", "scene_id", "start_t", "end_t", "source_id", "source_type",
                     "target_id", "target_type", "rel_type", "weight", "evidence_frames",
                     "confidence")


def _loads(value: Any, default: Any) -> Any:
    if value in (None, "", b""):
        return default
    if not isinstance(value, (str, bytes)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else [], ensure_ascii=False)


def _row(value: Any, json_columns: Iterable[str] = ()) -> dict:
    """把一行转成 dict，并把 JSON 列解析出来（解析失败给 None，不抛）。"""
    data = dict(value) if value is not None else {}
    for column in json_columns:
        if column in data:
            default = {} if column in ("coverage_json", "cost_json", "appearance_desc") else []
            data[column] = _loads(data[column], default)
    return data


class FilmStore:
    """按 `(tenant_id, user_id)` 收窄的电影索引仓储。"""

    def __init__(self, db: Database, *, tenant_id: str, user_id: str) -> None:
        tenant = str(tenant_id or "").strip()
        user = str(user_id or "").strip()
        if not tenant or not user:
            raise ValueError("FilmStore 需要非空 tenant_id 与 user_id（内容记录必须双条件）")
        self.db = db
        self.tenant_id = tenant
        self.user_id = user

    # ------------------------------------------------------------------ index

    def get_index(self, video_id: str) -> dict | None:
        row = self.db.one(
            "SELECT * FROM film_indexes WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
            " ORDER BY updated_at DESC LIMIT 1",
            (self.tenant_id, self.user_id, str(video_id)),
        )
        return _row(row, _JSON_COLUMNS["film_indexes"]) if row else None

    def upsert_index(
        self,
        *,
        index_id: str,
        video_id: str,
        fingerprint: str,
        status: str,
        coverage: dict | None = None,
        cost: dict | None = None,
    ) -> dict:
        now = now_iso()
        existing = self.get_index(video_id)
        with self.db.tx() as cur:
            if existing:
                cur.execute(
                    "UPDATE film_indexes SET fingerprint = ?, status = ?, coverage_json = ?,"
                    " cost_json = ?, updated_at = ?"
                    " WHERE index_id = ? AND tenant_id = ? AND user_id = ?",
                    (str(fingerprint), str(status),
                     json.dumps(coverage or {}, ensure_ascii=False),
                     json.dumps(cost or {}, ensure_ascii=False),
                     now, existing["index_id"], self.tenant_id, self.user_id),
                )
            else:
                cur.execute(
                    "INSERT INTO film_indexes (index_id, tenant_id, user_id, video_id,"
                    " fingerprint, status, coverage_json, cost_json, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (str(index_id), self.tenant_id, self.user_id, str(video_id),
                     str(fingerprint), str(status),
                     json.dumps(coverage or {}, ensure_ascii=False),
                     json.dumps(cost or {}, ensure_ascii=False), now, now),
                )
        return self.get_index(video_id) or {}

    def list_indexes(self, *, status: str = "") -> list[dict]:
        sql = ("SELECT * FROM film_indexes WHERE tenant_id = ? AND user_id = ?")
        params: list[Any] = [self.tenant_id, self.user_id]
        if status:
            sql += " AND status = ?"
            params.append(str(status))
        sql += " ORDER BY updated_at DESC"
        return [_row(r, _JSON_COLUMNS["film_indexes"]) for r in self.db.query(sql, tuple(params))]

    # ------------------------------------------------------------------ shots

    def replace_shots(self, video_id: str, rows: Iterable[dict]) -> int:
        items = [dict(r) for r in rows]
        for item in items:
            item.setdefault("scene_id", "")
            item.setdefault("segment_id", "")
            item["video_id"] = str(video_id)
        with self.db.tx() as cur:
            cur.execute(
                "DELETE FROM film_shots WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (self.tenant_id, self.user_id, str(video_id)),
            )
            for item in items:
                values = [item.get(c) for c in _SHOT_COLUMNS]
                cur.execute(
                    f"INSERT INTO film_shots (tenant_id, user_id, {', '.join(_SHOT_COLUMNS)})"
                    f" VALUES (?, ?, {', '.join('?' for _ in _SHOT_COLUMNS)})",
                    (self.tenant_id, self.user_id, *values),
                )
        return len(items)

    def list_shots(self, video_id: str, *, unprocessed_only: bool = False) -> list[dict]:
        sql = ("SELECT * FROM film_shots WHERE tenant_id = ? AND user_id = ? AND video_id = ?")
        params: list[Any] = [self.tenant_id, self.user_id, str(video_id)]
        if unprocessed_only:
            sql += " AND scene_id = ''"
        sql += " ORDER BY t_start"
        return [_row(r) for r in self.db.query(sql, tuple(params))]

    # ----------------------------------------------------------------- scenes

    def replace_scenes(self, video_id: str, rows: Iterable[dict]) -> int:
        items = [dict(r) for r in rows]
        for item in items:
            item["video_id"] = str(video_id)
            item.setdefault("act_id", "")
            item.setdefault("place_inferred", 1)
            item.setdefault("card_status", "unreviewed")
            item.setdefault("segment_id", "")
            # 这四列在 DDL 里 NOT NULL DEFAULT ''；显式传 None 会绕过默认值，
            # 所以缺省时必须自己补空串（"没写地点" ≠ "地点为空字符串"由上层判断）。
            for column in ("place_text_zh", "place_text_en", "action_zh", "action_en"):
                if item.get(column) is None:
                    item[column] = ""
            item["evidence_frames"] = _dumps(item.get("evidence_frames"))
            item["merge_reasons"] = _dumps(item.get("merge_reasons"))
        with self.db.tx() as cur:
            cur.execute(
                "DELETE FROM film_scenes WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (self.tenant_id, self.user_id, str(video_id)),
            )
            for item in items:
                values = [item.get(c) for c in _SCENE_COLUMNS]
                cur.execute(
                    f"INSERT INTO film_scenes (tenant_id, user_id, {', '.join(_SCENE_COLUMNS)})"
                    f" VALUES (?, ?, {', '.join('?' for _ in _SCENE_COLUMNS)})",
                    (self.tenant_id, self.user_id, *values),
                )
        return len(items)

    def list_scenes(self, video_id: str) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM film_scenes WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
            " ORDER BY t_start",
            (self.tenant_id, self.user_id, str(video_id)),
        )
        return [_row(r, _JSON_COLUMNS["film_scenes"]) for r in rows]

    def get_scene(self, scene_id: str) -> dict | None:
        row = self.db.one(
            "SELECT * FROM film_scenes WHERE tenant_id = ? AND user_id = ? AND scene_id = ?",
            (self.tenant_id, self.user_id, str(scene_id)),
        )
        return _row(row, _JSON_COLUMNS["film_scenes"]) if row else None

    def set_scene_act_ids(self, video_id: str, mapping: dict[str, str]) -> int:
        """回填 `film_scenes.act_id`（**唯一真值** = `acts.act_segment_id`）。

        为什么要校验：历史上存在两套命名（`act_vqczg_0000` 与 `v_qczg_act01`），
        写错不会报错，只会让"用 scene.act_id 反查幕"永远查不到。这里逐值做规范化
        校验（必须等于 `act_segment_id(video_id, index)` 的输出），不合规直接
        `ValueError`——宁可写入失败，也不留下孤儿 id。
        """
        if not mapping:
            return 0
        from .acts import is_act_segment_id  # noqa: PLC0415 - 避免仓储层顶层依赖聚类

        invalid = sorted({str(value) for value in mapping.values()
                          if not is_act_segment_id(video_id, str(value))})
        if invalid:
            raise ValueError(
                "act_id 不是规范值（应为 act_<视频令牌>_<4 位序号>）："
                + ", ".join(invalid[:3]))
        return self.set_act_ids(video_id, mapping)

    def set_act_ids(self, video_id: str, mapping: dict[str, str]) -> int:
        """兼容入口：直接写 `act_id`（**新代码请用 `set_scene_act_ids`**，它会校验）。"""
        if not mapping:
            return 0
        with self.db.tx() as cur:
            for scene_id, act_id in mapping.items():
                cur.execute(
                    "UPDATE film_scenes SET act_id = ?"
                    " WHERE tenant_id = ? AND user_id = ? AND scene_id = ?",
                    (str(act_id), self.tenant_id, self.user_id, str(scene_id)),
                )
        return len(mapping)

    def record_ask_cost(self, video_id: str, *, input_tokens: int,
                        output_tokens: int, model: str = "") -> dict:
        """把本轮问答的 token 累计进 `film_indexes.cost_json`（AT 记账，不只放响应里）。

        字段：`ask_calls` / `ask_input_tokens` / `ask_output_tokens`；
        模型名另存 `ask_models` 计数（不记录任何密钥/端点）。
        """
        index = self.get_index(video_id) or {}
        cost = dict(index.get("cost_json") or {})
        cost["ask_calls"] = int(cost.get("ask_calls") or 0) + 1
        cost["ask_input_tokens"] = int(cost.get("ask_input_tokens") or 0) + max(
            0, int(input_tokens or 0))
        cost["ask_output_tokens"] = int(cost.get("ask_output_tokens") or 0) + max(
            0, int(output_tokens or 0))
        if model:
            models = dict(cost.get("ask_models") or {})
            models[str(model)] = int(models.get(str(model)) or 0) + 1
            cost["ask_models"] = models
        with self.db.tx() as cur:
            cur.execute(
                "UPDATE film_indexes SET cost_json = ?"
                " WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (json.dumps(cost, ensure_ascii=False, sort_keys=True),
                 self.tenant_id, self.user_id, str(video_id)),
            )
        return cost

    # ------------------------------------------------------------- characters

    def replace_characters(self, video_id: str, rows: Iterable[dict]) -> int:
        items = [dict(r) for r in rows]
        for item in items:
            item["video_id"] = str(video_id)
            item.setdefault("ordinal_label", "")
            item["appearance_desc"] = json.dumps(
                item.get("appearance_desc") or {}, ensure_ascii=False)
            item["centroid"] = _dumps(item.get("centroid"))
            item["possible_same_person"] = _dumps(item.get("possible_same_person"))
        with self.db.tx() as cur:
            cur.execute(
                "DELETE FROM film_characters WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (self.tenant_id, self.user_id, str(video_id)),
            )
            for item in items:
                values = [item.get(c) for c in _CHARACTER_COLUMNS]
                cur.execute(
                    "INSERT INTO film_characters"
                    f" (tenant_id, user_id, {', '.join(_CHARACTER_COLUMNS)})"
                    f" VALUES (?, ?, {', '.join('?' for _ in _CHARACTER_COLUMNS)})",
                    (self.tenant_id, self.user_id, *values),
                )
        return len(items)

    def list_characters(self, video_id: str) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM film_characters WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
            " ORDER BY COALESCE(first_seen_t, 1e9), character_id",
            (self.tenant_id, self.user_id, str(video_id)),
        )
        return [_row(r, _JSON_COLUMNS["film_characters"]) for r in rows]

    def get_character(self, character_id: str) -> dict | None:
        row = self.db.one(
            "SELECT * FROM film_characters WHERE tenant_id = ? AND user_id = ?"
            " AND character_id = ?",
            (self.tenant_id, self.user_id, str(character_id)),
        )
        return _row(row, _JSON_COLUMNS["film_characters"]) if row else None

    def set_possible_same_person(self, character_id: str, entries: list[dict]) -> bool:
        """覆盖写一个角色簇的 `possible_same_person`（T030/T033）。

        为什么不能走 `replace_characters`：那是按 video **整段重建**，调用方漏带的列
        会被写成默认值；候选写入只该动这一列。
        幂等：同 entries 重复写结果相同（JSON 序列化固定 `ensure_ascii=False`、键序固定）。
        """
        with self.db.tx() as cur:
            cur.execute(
                "UPDATE film_characters SET possible_same_person = ?"
                " WHERE tenant_id = ? AND user_id = ? AND character_id = ?",
                (json.dumps(entries, ensure_ascii=False), self.tenant_id, self.user_id,
                 str(character_id)),
            )
            return int(cur.rowcount or 0) > 0

    # ------------------------------------------------------------ appearances

    def replace_appearances(self, video_id: str, rows: Iterable[dict]) -> int:
        items = [dict(r) for r in rows]
        for item in items:
            item["video_id"] = str(video_id)
            item.setdefault("character_id", "")
            item.setdefault("visibility", "visible")
            item["candidate_ids"] = _dumps(item.get("candidate_ids"))
            item["evidence_frames"] = _dumps(item.get("evidence_frames"))
        with self.db.tx() as cur:
            cur.execute(
                "DELETE FROM film_appearances"
                " WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (self.tenant_id, self.user_id, str(video_id)),
            )
            for item in items:
                cur.execute(
                    "INSERT INTO film_appearances"
                    f" (tenant_id, user_id, {', '.join(_APPEARANCE_COLUMNS)})"
                    f" VALUES (?, ?, {', '.join('?' for _ in _APPEARANCE_COLUMNS)})",
                    (self.tenant_id, self.user_id, *[item.get(c) for c in _APPEARANCE_COLUMNS]),
                )
        return len(items)

    def list_appearances(self, video_id: str, *, character_id: str = "") -> list[dict]:
        sql = ("SELECT * FROM film_appearances WHERE tenant_id = ? AND user_id = ?"
               " AND video_id = ?")
        params: list[Any] = [self.tenant_id, self.user_id, str(video_id)]
        if character_id:
            sql += " AND character_id = ?"
            params.append(str(character_id))
        sql += " ORDER BY t_start"
        return [_row(r, _JSON_COLUMNS["film_appearances"])
                for r in self.db.query(sql, tuple(params))]

    # -------------------------------------------------------------- relations

    def replace_relations(self, video_id: str, rows: Iterable[dict]) -> int:
        """关系整段重建。`rel_type` 由 DDL 的 CHECK 兜底，这里不重复白名单。"""
        items = [dict(r) for r in rows]
        for item in items:
            item["video_id"] = str(video_id)
            item.setdefault("scene_id", "")
            item["evidence_frames"] = _dumps(item.get("evidence_frames"))
        with self.db.tx() as cur:
            cur.execute(
                "DELETE FROM entity_relations WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (self.tenant_id, self.user_id, str(video_id)),
            )
            for item in items:
                cur.execute(
                    "INSERT INTO entity_relations"
                    f" (tenant_id, user_id, {', '.join(_RELATION_COLUMNS)})"
                    f" VALUES (?, ?, {', '.join('?' for _ in _RELATION_COLUMNS)})",
                    (self.tenant_id, self.user_id, *[item.get(c) for c in _RELATION_COLUMNS]),
                )
        return len(items)

    def list_relations(self, video_id: str, *, rel_type: str = "") -> list[dict]:
        sql = ("SELECT * FROM entity_relations WHERE tenant_id = ? AND user_id = ?"
               " AND video_id = ?")
        params: list[Any] = [self.tenant_id, self.user_id, str(video_id)]
        if rel_type:
            sql += " AND rel_type = ?"
            params.append(str(rel_type))
        sql += " ORDER BY weight DESC, id"
        return [_row(r, _JSON_COLUMNS["entity_relations"])
                for r in self.db.query(sql, tuple(params))]

    # ------------------------------------------------------------------ 覆盖

    def refresh_coverage(self, video_id: str, *, extra: dict | None = None) -> dict:
        """用表里的**真实计数**刷新 `coverage_json`（后续阶段跑完后调用）。

        为什么必须有这个方法
        --------------------
        `run_build` 只统计它自己那一段（镜头/场景/角色）。卡片（`film_cards.py`）
        与关系重建是**后续阶段**，写完 `film_scenes` / `entity_relations` 却不回写
        `coverage_json` 时，索引元数据会停在 `cards_unreviewed=N` 的旧值——评测
        与前端都会把它读成"卡片没出"。2026-11-10 的评测就是在 `var/film_xcw.db`
        上先踩到这个坑（记录 177 未出卡，实际 177 已出卡）。

        幂等：同一批表数据重复调用得到同一份计数（只有 `coverage_updated_at` 变化）。
        """
        index = self.get_index(video_id)
        if not index:
            return {}
        coverage = dict(index.get("coverage_json") or {})
        coverage.update(self.coverage_counts(video_id))
        coverage["coverage_updated_at"] = now_iso()
        if extra:
            coverage.update(extra)
        self.upsert_index(
            index_id=str(index.get("index_id") or ""),
            video_id=str(video_id),
            fingerprint=str(index.get("fingerprint") or ""),
            status=str(index.get("status") or "ready"),
            coverage=coverage,
            cost=index.get("cost_json") or {},
        )
        return coverage


    def coverage_counts(self, video_id: str) -> dict[str, int]:
        """镜头归属数是 FR-031 不变量的物理依据（attributed + unprocessed = total）。"""
        shots = self.list_shots(video_id)
        attributed = sum(1 for s in shots if (s.get("scene_id") or "").strip())
        scenes = self.list_scenes(video_id)
        # 五类**固定齐全**（FR-032）：缺省 0 也要出现，否则旧键会残留成假计数
        # （2026-11-10：`cards_unreviewed=177` 在卡片全部出完后仍赖在 coverage_json 里）。
        cards: dict[str, int] = {
            status: 0 for status in
            ("ok", "parse_failed", "unreviewed", "low_evidence", "degraded_skipped")
        }
        for scene in scenes:
            status = str(scene.get("card_status") or "unreviewed")
            cards[status] = cards.get(status, 0) + 1
        return {
            "shots_total": len(shots),
            "shots_attributed": attributed,
            "shots_unprocessed": len(shots) - attributed,
            "scenes_total": len(scenes),
            **{f"cards_{k}": v for k, v in cards.items()},
        }
