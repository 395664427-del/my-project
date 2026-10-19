"""数据访问层：所有 SQL 都在这儿，业务层只调用函数。

**租户隔离的唯一实现点**：需要按租户过滤的查询一律把 `tenant_id` 写进 WHERE 子句，
而不是"查出来再在 Python 里判断"——后者漏一个分支就是越权（FR-004）。
取不到时返回 `None`，由接口层统一转成 404（与不存在不可区分，FR-005）。
"""

from __future__ import annotations

import json

from .db import Database, loads, now_iso, row_to_dict
from .security import gen_id, hash_api_key, hash_password

# ---------------------------------------------------------------------------
# 引导
# ---------------------------------------------------------------------------
def bootstrap_admin(db: Database, *, username: str, password: str, tenant_name: str) -> dict:
    """第一次启动时建立平台管理员与其租户；已存在则原样返回（**绝不重置口令**）。"""
    existing = db.one("SELECT * FROM users WHERE username = ?", (username,))
    if existing:
        return {"created": False, "user": row_to_dict(existing)}

    tenant_id = gen_id("t_")
    user_id = gen_id("u_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO tenants (id, name, created_at, default_lang, call_quota, calls_used, enabled)"
            " VALUES (?,?,?,?,?,?,1)",
            (tenant_id, tenant_name or username, now_iso(), "zh", 0, 0),
        )
        cur.execute(
            "INSERT INTO users (id, tenant_id, username, display_name, password_hash, role, lang,"
            " enabled, created_at, token_epoch) VALUES (?,?,?,?,?,?,?,?,?,0)",
            (user_id, tenant_id, username, username, hash_password(password),
             "platform_admin", "zh", 1, now_iso()),
        )
    return {"created": True, "user": row_to_dict(db.one("SELECT * FROM users WHERE id = ?", (user_id,)))}


# ---------------------------------------------------------------------------
# 租户
# ---------------------------------------------------------------------------
def get_tenant(db: Database, tenant_id: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM tenants WHERE id = ?", (tenant_id,))) or None


def list_tenants(db: Database) -> list[dict]:
    rows = db.query("""
        SELECT t.*,
               (SELECT COUNT(*) FROM users u WHERE u.tenant_id = t.id) AS user_count,
               (SELECT COUNT(*) FROM tasks k WHERE k.tenant_id = t.id) AS task_count
        FROM tenants t ORDER BY t.created_at
    """)
    return [dict(r) for r in rows]


def update_tenant(db: Database, tenant_id: str, patch: dict) -> dict | None:
    fields, params = [], []
    for key in ("name", "default_lang", "call_quota", "enabled"):
        if key in patch and patch[key] is not None:
            fields.append(f"{key} = ?")
            params.append(int(patch[key]) if key in ("enabled", "call_quota") else patch[key])
    if not fields:
        return get_tenant(db, tenant_id)
    params.append(tenant_id)
    with db.tx() as cur:
        cur.execute(f"UPDATE tenants SET {', '.join(fields)} WHERE id = ?", tuple(params))
    return get_tenant(db, tenant_id)


def bump_tenant_calls(db: Database, tenant_id: str, delta: int) -> None:
    if delta <= 0:
        return
    with db.tx() as cur:
        cur.execute("UPDATE tenants SET calls_used = calls_used + ? WHERE id = ?", (delta, tenant_id))


# ---------------------------------------------------------------------------
# 用户
# ---------------------------------------------------------------------------
def get_user_by_username(db: Database, username: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM users WHERE username = ?", (username,))) or None


def get_user(db: Database, user_id: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM users WHERE id = ?", (user_id,))) or None


def list_users(db: Database, tenant_id: str | None = None) -> list[dict]:
    if tenant_id:
        rows = db.query("""SELECT u.*, t.name AS tenant_name,
                                  (SELECT COUNT(*) FROM tasks k WHERE k.user_id = u.id) AS task_count,
                                  (SELECT scope FROM model_configs m WHERE m.scope='user' AND m.owner_id=u.id) AS user_cfg_scope
                           FROM users u JOIN tenants t ON t.id = u.tenant_id
                           WHERE u.tenant_id = ? ORDER BY u.created_at""", (tenant_id,))
    else:
        rows = db.query("""SELECT u.*, t.name AS tenant_name,
                                  (SELECT COUNT(*) FROM tasks k WHERE k.user_id = u.id) AS task_count,
                                  (SELECT scope FROM model_configs m WHERE m.scope='user' AND m.owner_id=u.id) AS user_cfg_scope
                           FROM users u JOIN tenants t ON t.id = u.tenant_id
                           ORDER BY u.created_at""")
    out = []
    for r in rows:
        d = dict(r)
        d.pop("password_hash", None)
        d["model_source"] = "user" if d.pop("user_cfg_scope", None) else ""
        out.append(d)
    return out


def create_user(db: Database, *, tenant_id: str, username: str, password: str,
                display_name: str = "", role: str = "member", lang: str = "") -> dict:
    user_id = gen_id("u_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO users (id, tenant_id, username, display_name, password_hash, role, lang,"
            " enabled, created_at, token_epoch) VALUES (?,?,?,?,?,?,?,1,?,0)",
            (user_id, tenant_id, username, display_name or username, hash_password(password),
             role, lang, now_iso()),
        )
    return get_user(db, user_id) or {}


def create_tenant(db: Database, name: str, default_lang: str = "zh") -> dict:
    tenant_id = gen_id("t_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO tenants (id, name, created_at, default_lang, call_quota, calls_used, enabled)"
            " VALUES (?,?,?,?,0,0,1)",
            (tenant_id, name, now_iso(), default_lang),
        )
    return get_tenant(db, tenant_id) or {}


def update_user(db: Database, user_id: str, patch: dict, *, bump_epoch: bool = False) -> dict | None:
    fields, params = [], []
    for key in ("display_name", "role", "lang", "enabled"):
        if key in patch and patch[key] is not None:
            fields.append(f"{key} = ?")
            params.append(int(patch[key]) if key == "enabled" else patch[key])
    if patch.get("password"):
        fields.append("password_hash = ?")
        params.append(hash_password(str(patch["password"])))
        bump_epoch = True  # 改密必须让旧令牌失效
    if bump_epoch:
        fields.append("token_epoch = token_epoch + 1")
    if not fields:
        return get_user(db, user_id)
    params.append(user_id)
    with db.tx() as cur:
        cur.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", tuple(params))
    return get_user(db, user_id)


def touch_login(db: Database, user_id: str) -> None:
    with db.tx() as cur:
        cur.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso(), user_id))


def count_active_platform_admins(db: Database) -> int:
    row = db.one("SELECT COUNT(*) AS n FROM users WHERE role='platform_admin' AND enabled=1")
    return int(row["n"]) if row else 0


# ---------------------------------------------------------------------------
# API Key
# ---------------------------------------------------------------------------
def create_api_key(db: Database, *, tenant_id: str, user_id: str, label: str,
                   prefix: str, digest: str) -> dict:
    key_id = gen_id("k_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO api_keys (id, tenant_id, user_id, label, prefix, key_hash, created_at, calls)"
            " VALUES (?,?,?,?,?,?,?,0)",
            (key_id, tenant_id, user_id, label, prefix, digest, now_iso()),
        )
    return row_to_dict(db.one("SELECT * FROM api_keys WHERE id = ?", (key_id,)))


def list_api_keys(db: Database, tenant_id: str) -> list[dict]:
    rows = db.query("SELECT * FROM api_keys WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,))
    return [dict(r) for r in rows]


def find_api_key(db: Database, full_key: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM api_keys WHERE key_hash = ?", (hash_api_key(full_key),))) or None


def revoke_api_key(db: Database, tenant_id: str, key_id: str) -> dict | None:
    row = db.one("SELECT * FROM api_keys WHERE id = ? AND tenant_id = ?", (key_id, tenant_id))
    if not row:
        return None
    if not row["revoked_at"]:
        with db.tx() as cur:
            cur.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ?", (now_iso(), key_id))
    return row_to_dict(db.one("SELECT * FROM api_keys WHERE id = ?", (key_id,)))


def touch_api_key(db: Database, key_id: str) -> None:
    with db.tx() as cur:
        cur.execute("UPDATE api_keys SET last_used_at = ?, calls = calls + 1 WHERE id = ?",
                    (now_iso(), key_id))


# ---------------------------------------------------------------------------
# 模型配置
# ---------------------------------------------------------------------------
def get_model_config(db: Database, scope: str, owner_id: str = "") -> dict | None:
    row = db.one("SELECT * FROM model_configs WHERE scope = ? AND owner_id = ?", (scope, owner_id))
    if not row:
        return None
    d = dict(row)
    d["models"] = loads(d.pop("models_json", "[]"), [])
    return d


#: 每个作用域保留的历史版本数（超出后删最旧的）
CONFIG_HISTORY_KEEP = 10


def _archive_config(db: Database, existing: dict, *, reason: str) -> None:
    """把**被覆盖前**的配置留一份历史（密文原样保存，不解密、不落明文）。"""
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO model_config_history (id, scope, owner_id, preset, label, kind, base_url,"
            " api_key_enc, api_key_hint, models_json, fast_model, strong_model, saved_at, saved_by,"
            " reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (gen_id("mch_"), existing.get("scope", ""), existing.get("owner_id", ""),
             existing.get("preset", ""), existing.get("label", ""), existing.get("kind", "openai"),
             existing.get("base_url", ""), existing.get("api_key_enc", ""),
             existing.get("api_key_hint", ""),
             json.dumps(list(existing.get("models") or []), ensure_ascii=False),
             existing.get("fast_model", ""), existing.get("strong_model", ""),
             existing.get("updated_at") or now_iso(), existing.get("updated_by", ""), reason),
        )
        # 只留最近 N 份（按时间倒序保留）——历史是"后悔药"，不是审计档案
        cur.execute(
            "DELETE FROM model_config_history WHERE id IN ("
            " SELECT id FROM model_config_history WHERE scope = ? AND owner_id = ?"
            " ORDER BY saved_at DESC, id DESC LIMIT -1 OFFSET ?)",
            (existing.get("scope", ""), existing.get("owner_id", ""), CONFIG_HISTORY_KEEP),
        )


def _config_materially_changed(old: dict, new: dict) -> bool:
    """只有"实质变更"才值得留历史：换 Key、换网关、换模型。纯改显示名不占历史。"""
    for key in ("base_url", "api_key_enc", "fast_model", "strong_model", "preset"):
        if (old.get(key) or "") != (new.get(key) or ""):
            return True
    return list(old.get("models") or []) != list(new.get("models") or [])


def upsert_model_config(db: Database, *, scope: str, owner_id: str = "", preset: str, label: str,
                        kind: str, base_url: str, api_key_enc: str, api_key_hint: str,
                        models: list[str], fast_model: str, strong_model: str,
                        vision: bool = True, updated_by: str = "") -> dict:
    existing = get_model_config(db, scope, owner_id)
    now = now_iso()
    if existing:
        candidate = {"base_url": base_url, "api_key_enc": api_key_enc, "fast_model": fast_model,
                     "strong_model": strong_model, "preset": preset, "models": models}
        if _config_materially_changed(existing, candidate):
            _archive_config(db, existing, reason="覆盖旧配置时自动留存")
    values = (preset, label, kind, base_url, api_key_enc, api_key_hint,
              json.dumps(list(models), ensure_ascii=False), fast_model, strong_model,
              int(bool(vision)), now, updated_by)
    with db.tx() as cur:
        if existing:
            cur.execute(
                "UPDATE model_configs SET preset=?, label=?, kind=?, base_url=?, api_key_enc=?,"
                " api_key_hint=?, models_json=?, fast_model=?, strong_model=?, vision=?,"
                " updated_at=?, updated_by=?, enabled=1 WHERE scope=? AND owner_id=?",
                values + (scope, owner_id),
            )
        else:
            cur.execute(
                "INSERT INTO model_configs (preset, label, kind, base_url, api_key_enc, api_key_hint,"
                " models_json, fast_model, strong_model, vision, updated_at, updated_by, enabled,"
                " scope, owner_id, id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)",
                values + (scope, owner_id, gen_id("mc_")),
            )
    return get_model_config(db, scope, owner_id) or {}


def list_config_history(db: Database, scope: str, owner_id: str = "", *, limit: int = 10) -> list[dict]:
    """历史版本（**不含密钥内容**：只回掩码与元数据）。

    `is_current` = "内容与当前生效配置一致"。为什么它有用：恢复某历史版本后，那条记录**不会**从
    历史里消失（我们不删用户数据），此时界面上必须能看出"这一版就是现在在用的"，
    否则用户会以为恢复没生效。判据是内容比对（密钥密文 + 网关 + 模型），不是"最后一条"。
    """
    current = get_model_config(db, scope, owner_id) or {}
    rows = db.query(
        "SELECT * FROM model_config_history WHERE scope = ? AND owner_id = ?"
        " ORDER BY saved_at DESC, id DESC LIMIT ?", (scope, owner_id, int(limit)))
    out = []
    for r in rows:
        d = dict(r)
        d["models"] = loads(d.pop("models_json", "[]"), [])
        # 先记下"这一版有没有密钥"，再把密文摘掉：接口只需要知道**有没有**，不需要内容
        d["has_key"] = bool(d.get("api_key_enc"))
        d["is_current"] = bool(current) and all(
            (d.get(k) or "") == (current.get(k) or "")
            for k in ("api_key_enc", "base_url", "fast_model", "strong_model", "preset")
        ) and list(d.get("models") or []) == list(current.get("models") or [])
        d.pop("api_key_enc", None)
        out.append(d)
    return out


def get_config_history_entry(db: Database, scope: str, owner_id: str, entry_id: str) -> dict | None:
    row = db.one("SELECT * FROM model_config_history WHERE id = ? AND scope = ? AND owner_id = ?",
                 (entry_id, scope, owner_id))
    if not row:
        return None
    d = dict(row)
    d["models"] = loads(d.pop("models_json", "[]"), [])
    return d


def delete_model_config(db: Database, scope: str, owner_id: str = "") -> bool:
    with db.tx() as cur:
        cur.execute("DELETE FROM model_configs WHERE scope = ? AND owner_id = ?", (scope, owner_id))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# 视频资产
# ---------------------------------------------------------------------------
def create_video(db: Database, *, tenant_id: str, user_id: str, name: str, rel_path: str,
                 size_bytes: int, probe: dict, notes: list[str] | None = None) -> dict:
    video_id = gen_id("v_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO videos (id, tenant_id, user_id, name, rel_path, size_bytes, duration_s, fps,"
            " width, height, n_frames, notes_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (video_id, tenant_id, user_id, name, rel_path, int(size_bytes),
             float(probe.get("duration_s") or 0), float(probe.get("fps") or 0),
             int(probe.get("width") or 0), int(probe.get("height") or 0),
             int(probe.get("n_frames") or 0),
             json.dumps(notes or [], ensure_ascii=False), now_iso()),
        )
    return get_video(db, tenant_id, video_id) or {}


def get_video(db: Database, tenant_id: str, video_id: str) -> dict | None:
    row = db.one("SELECT * FROM videos WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL",
                 (video_id, tenant_id))
    return row_to_dict(row) or None


def list_videos(db: Database, tenant_id: str) -> list[dict]:
    rows = db.query("""
        SELECT v.*, (SELECT COUNT(*) FROM tasks k WHERE k.video_id = v.id) AS task_count
        FROM videos v WHERE v.tenant_id = ? AND v.deleted_at IS NULL ORDER BY v.created_at DESC
    """, (tenant_id,))
    out = []
    for r in rows:
        d = dict(r)
        d["notes"] = loads(d.pop("notes_json", "[]"), [])
        out.append(d)
    return out


def soft_delete_video(db: Database, tenant_id: str, video_id: str) -> bool:
    with db.tx() as cur:
        cur.execute("UPDATE videos SET deleted_at = ? WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL",
                    (now_iso(), video_id, tenant_id))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------
def create_task(db: Database, *, tenant_id: str, user_id: str, video_id: str, mode: str,
                concern: str, pack: str, strictness: str, lang: str,
                model_source: str, model_label: str, model_fast: str, model_strong: str) -> dict:
    task_id = gen_id("task_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO tasks (id, tenant_id, user_id, video_id, mode, concern, pack, strictness, lang,"
            " status, model_source, model_label, model_fast, model_strong, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,'queued',?,?,?,?,?)",
            (task_id, tenant_id, user_id, video_id, mode, concern, pack, strictness, lang,
             model_source, model_label, model_fast, model_strong, now_iso()),
        )
    return get_task(db, tenant_id, task_id) or {}


def get_task(db: Database, tenant_id: str, task_id: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM tasks WHERE id = ? AND tenant_id = ?", (task_id, tenant_id))) or None


def list_tasks(db: Database, tenant_id: str, limit: int = 200) -> list[dict]:
    rows = db.query("SELECT * FROM tasks WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, limit))
    return [dict(r) for r in rows]


def update_task(db: Database, task_id: str, **fields) -> None:
    allowed = {"status", "error", "exit_code", "run_dir", "started_at", "ended_at",
               "cancel_requested", "calls", "input_tokens", "output_tokens"}
    sets, params = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            params.append(v)
    if not sets:
        return
    params.append(task_id)
    with db.tx() as cur:
        cur.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", tuple(params))


def queued_before(db: Database, tenant_id: str, task_id: str) -> int:
    """队列位次（同租户内我前面还有几个排队中的任务）。"""
    row = db.one(
        "SELECT COUNT(*) AS n FROM tasks WHERE tenant_id = ? AND status = 'queued' AND created_at <"
        " (SELECT created_at FROM tasks WHERE id = ?)", (tenant_id, task_id))
    return int(row["n"]) if row else 0


def tasks_with_status(db: Database, *statuses: str) -> list[dict]:
    """跨租户的小范围查询——**仅供 worker 与启动恢复使用**，接口层不得调用。"""
    marks = ",".join("?" for _ in statuses)
    return [dict(r) for r in db.query(f"SELECT * FROM tasks WHERE status IN ({marks})", tuple(statuses))]


def mark_interrupted(db: Database, reason: str) -> int:
    """启动时把"运行中/排队中"的孤儿任务明确置为失败（FR-022：不得停留在假的运行中）。"""
    with db.tx() as cur:
        cur.execute("UPDATE tasks SET status='failed', error=?, ended_at=? WHERE status IN ('running','queued')",
                    (reason, now_iso()))
        return cur.rowcount


# ---------------------------------------------------------------------------
# 审计（追加式）
# ---------------------------------------------------------------------------
def audit(db: Database, *, action: str, actor: str = "", tenant_id: str = "", user_id: str = "",
          target: str = "", result: str = "ok", detail: str = "", request_id: str = "", ip: str = "") -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO audit (id, ts, tenant_id, user_id, actor, action, target, result, detail,"
            " request_id, ip) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (gen_id("a_"), now_iso(), tenant_id, user_id, actor, action, target, result, detail,
             request_id, ip),
        )


def list_audit(db: Database, tenant_id: str | None = None, *, limit: int = 100,
               action: str = "") -> list[dict]:
    sql = "SELECT * FROM audit"
    where, params = [], []
    if tenant_id is not None:
        where.append("tenant_id = ?")
        params.append(tenant_id)
    if action:
        where.append("action = ?")
        params.append(action)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC, id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in db.query(sql, tuple(params))]


def audit_actions(db: Database) -> list[str]:
    return [r["action"] for r in db.query("SELECT DISTINCT action FROM audit ORDER BY action")]


# ---------------------------------------------------------------------------
# 平台设置（键值）
# ---------------------------------------------------------------------------
def get_settings_map(db: Database) -> dict:
    return {r["key"]: loads(r["value"], r["value"]) for r in db.query("SELECT key, value FROM settings")}


def put_settings(db: Database, patch: dict) -> None:
    with db.tx() as cur:
        for key, value in patch.items():
            cur.execute("INSERT INTO settings (key, value) VALUES (?, ?)"
                        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value, ensure_ascii=False)))
