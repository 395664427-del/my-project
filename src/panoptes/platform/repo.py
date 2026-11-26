"""数据访问层：所有 SQL 都在这儿，业务层只调用函数。

**租户隔离的唯一实现点**：需要按租户过滤的查询一律把 `tenant_id` 写进 WHERE 子句，
而不是"查出来再在 Python 里判断"——后者漏一个分支就是越权（FR-004）。
取不到时返回 `None`，由接口层统一转成 404（与不存在不可区分，FR-005）。
"""

from __future__ import annotations

import json

from .db import Database, loads, now_iso, now_iso_us, row_to_dict
from .migrations import DEFAULT_MAX_RUNNING_TASKS, DEFAULT_STORAGE_QUOTA_BYTES
from .security import gen_id, hash_api_key, hash_password

# ---------------------------------------------------------------------------
# 引导
# ---------------------------------------------------------------------------
def bootstrap_admin(db: Database, *, username: str, password: str, tenant_name: str) -> dict:
    """第一次启动时建立平台管理员与其租户；已存在则原样返回（**绝不重置口令**）。

    运营者账号显式 0=不限（不受 056 M5 新注册运营默认配额影响，跨新旧库口径一致）。
    """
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
            " enabled, created_at, token_epoch, storage_quota_bytes, max_running_tasks)"
            " VALUES (?,?,?,?,?,?,?,?,?,0,0,0)",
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
               (SELECT COUNT(*) FROM tasks k WHERE k.tenant_id = t.id AND k.deleted_at IS NULL) AS task_count
        FROM tenants t ORDER BY t.created_at
    """)
    return [dict(r) for r in rows]


def update_tenant(db: Database, tenant_id: str, patch: dict) -> dict | None:
    fields, params = [], []
    numeric = {"enabled", "call_quota", "max_running_tasks", "retention_days",
               "video_retention_days"}
    for key in ("name", "default_lang", "call_quota", "enabled", "max_running_tasks",
                "retention_days", "video_retention_days"):
        if key in patch and patch[key] is not None:
            fields.append(f"{key} = ?")
            params.append(int(patch[key]) if key in numeric else patch[key])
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
                                  (SELECT COUNT(*) FROM tasks k WHERE k.user_id = u.id AND k.deleted_at IS NULL) AS task_count,
                                  (SELECT scope FROM model_configs m WHERE m.scope='user' AND m.owner_id=u.id) AS user_cfg_scope
                           FROM users u JOIN tenants t ON t.id = u.tenant_id
                           WHERE u.tenant_id = ? ORDER BY u.created_at""", (tenant_id,))
    else:
        rows = db.query("""SELECT u.*, t.name AS tenant_name,
                                  (SELECT COUNT(*) FROM tasks k WHERE k.user_id = u.id AND k.deleted_at IS NULL) AS task_count,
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
                display_name: str = "", role: str = "member", lang: str = "",
                storage_quota_bytes: int | None = None,
                max_running_tasks: int | None = None) -> dict:
    """新建用户。056 M5：新注册默认带运营配额（存储 20GB/并发 2，
    `migrations.DEFAULT_*`，与 config 运营默认同口径）；显式传 0 = 不限（管理员口径）。
    双方言一致：显式写列，不依赖列默认（旧 SQLite 库列默认无法加法修改）。
    既有行不回填（加法迁移纪律）。"""
    quota = DEFAULT_STORAGE_QUOTA_BYTES if storage_quota_bytes is None else int(storage_quota_bytes)
    running = DEFAULT_MAX_RUNNING_TASKS if max_running_tasks is None else int(max_running_tasks)
    if quota < 0 or running < 0:
        raise ValueError("配额不能为负")
    user_id = gen_id("u_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO users (id, tenant_id, username, display_name, password_hash, role, lang,"
            " enabled, created_at, token_epoch, storage_quota_bytes, max_running_tasks)"
            " VALUES (?,?,?,?,?,?,?,1,?,0,?,?)",
            (user_id, tenant_id, username, display_name or username, hash_password(password),
             role, lang, now_iso(), quota, running),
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
    # 056 US4：每用户存储/并发配额（0=不限；非负校验，镜像租户 PATCH）
    for key in ("storage_quota_bytes", "max_running_tasks"):
        if key in patch and patch[key] is not None:
            val = int(patch[key])
            if val < 0:
                raise ValueError(f"{key} 不能为负")
            fields.append(f"{key} = ?")
            params.append(val)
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
                   prefix: str, digest: str, rate_limit_per_min: int = 0) -> dict:
    key_id = gen_id("k_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO api_keys (id, tenant_id, user_id, label, prefix, key_hash, created_at,"
            " calls, rate_limit_per_min) VALUES (?,?,?,?,?,?,?,0,?)",
            (key_id, tenant_id, user_id, label, prefix, digest, now_iso(),
             max(0, int(rate_limit_per_min))),
        )
    return row_to_dict(db.one("SELECT * FROM api_keys WHERE id = ?", (key_id,)))


def list_api_keys(db: Database, tenant_id: str, user_id: str | None = None) -> list[dict]:
    sql = "SELECT * FROM api_keys WHERE tenant_id = ?"
    params: tuple = (tenant_id,)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    sql += " ORDER BY created_at DESC"
    rows = db.query(sql, params)
    return [dict(r) for r in rows]


def find_api_key(db: Database, full_key: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM api_keys WHERE key_hash = ?", (hash_api_key(full_key),))) or None


def revoke_api_key(db: Database, tenant_id: str, key_id: str,
                   user_id: str | None = None) -> dict | None:
    sql = "SELECT * FROM api_keys WHERE id = ? AND tenant_id = ?"
    params: tuple = (key_id, tenant_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    row = db.one(sql, params)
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
def _profile_dict(row) -> dict | None:
    if not row:
        return None
    d = dict(row)
    d["models"] = loads(d.pop("models_json", "[]"), [])
    d["tested_models"] = loads(d.pop("tested_models_json", "[]"), [])
    return d


def list_model_profiles(db: Database, scope: str, owner_id: str = "") -> list[dict]:
    rows = db.query(
        "SELECT * FROM model_profiles WHERE scope = ? AND owner_id = ?"
        " ORDER BY is_default DESC, created_at DESC", (scope, owner_id))
    return [p for p in (_profile_dict(r) for r in rows) if p]


def get_model_profile(db: Database, profile_id: str) -> dict | None:
    if not profile_id:
        return None
    return _profile_dict(db.one("SELECT * FROM model_profiles WHERE id = ?", (profile_id,)))


def get_default_model_profile(db: Database, scope: str, owner_id: str = "") -> dict | None:
    return _profile_dict(db.one(
        "SELECT * FROM model_profiles WHERE scope = ? AND owner_id = ? AND is_default = 1",
        (scope, owner_id)))


def get_model_config(db: Database, scope: str, owner_id: str = "") -> dict | None:
    """向后兼容：返回该作用域的**默认档案**（旧接口语义）。"""
    profile = get_default_model_profile(db, scope, owner_id)
    if profile:
        return profile
    # 理论上迁移已复制；保留旧表回退，保证刚升级且迁移被跳过的库仍可读。
    row = db.one("SELECT * FROM model_configs WHERE scope = ? AND owner_id = ?", (scope, owner_id))
    if not row:
        return None
    d = dict(row)
    d["models"] = loads(d.pop("models_json", "[]"), [])
    d["vision_ok"] = False
    d["tested_models"] = []
    d["is_default"] = True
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
        # 只留最近 N 份（按时间倒序保留）。用 NOT IN + LIMIT 而不是 SQLite 的
        # `LIMIT -1 OFFSET ?`，两种方言都支持。
        cur.execute(
            "DELETE FROM model_config_history WHERE scope = ? AND owner_id = ? AND id NOT IN ("
            " SELECT id FROM model_config_history WHERE scope = ? AND owner_id = ?"
            " ORDER BY saved_at DESC, id DESC LIMIT ?)",
            (existing.get("scope", ""), existing.get("owner_id", ""),
             existing.get("scope", ""), existing.get("owner_id", ""), CONFIG_HISTORY_KEEP),
        )


def _config_materially_changed(old: dict, new: dict) -> bool:
    """只有"实质变更"才值得留历史：换 Key、换网关、换模型。纯改显示名不占历史。"""
    for key in ("base_url", "api_key_enc", "fast_model", "strong_model", "preset"):
        if (old.get(key) or "") != (new.get(key) or ""):
            return True
    return list(old.get("models") or []) != list(new.get("models") or [])


def save_model_profile(db: Database, *, profile_id: str = "", scope: str, owner_id: str = "",
                       name: str = "", preset: str, label: str, kind: str, base_url: str,
                       api_key_enc: str, api_key_hint: str, models: list[str],
                       fast_model: str, strong_model: str, vision: bool = True,
                       updated_by: str = "") -> dict:
    """新建或更新一份档案。

    **验证状态与内容绑定**：base_url / 密钥 / 快强模型 / 模型清单任一变化，`vision_ok`
    立即归零。这样"测试通过后又改网关"不会留下一个看起来已验证、实际没测过的档案。
    """
    existing = None
    if profile_id:
        candidate = get_model_profile(db, profile_id)
        if candidate and candidate.get("scope") == scope and candidate.get("owner_id", "") == owner_id:
            existing = candidate
        else:
            raise ValueError("profile_not_found")

    # api_key 留空 = 沿用旧密文（界面不回显密钥）
    if not api_key_enc and existing:
        api_key_enc = existing.get("api_key_enc", "")
        api_key_hint = existing.get("api_key_hint", "")

    now = now_iso()
    changed = True
    if existing:
        changed = _config_materially_changed(existing, {
            "base_url": base_url, "api_key_enc": api_key_enc, "fast_model": fast_model,
            "strong_model": strong_model, "preset": preset, "models": models,
        })
        if changed:
            _archive_config(db, existing, reason="覆盖旧档案时自动留存")

    if existing:
        with db.tx() as cur:
            if changed:
                cur.execute(
                    "UPDATE model_profiles SET name=?, preset=?, label=?, kind=?, base_url=?,"
                    " api_key_enc=?, api_key_hint=?, models_json=?, fast_model=?, strong_model=?,"
                    " vision=?, vision_ok=0, tested_at='', tested_models_json='[]',"
                    " tested_fingerprint='', updated_at=?, updated_by=?, enabled=1 WHERE id=?",
                    (name, preset, label, kind, base_url, api_key_enc, api_key_hint,
                     json.dumps(list(models), ensure_ascii=False), fast_model, strong_model,
                     int(bool(vision)), now, updated_by, existing["id"]),
                )
            else:
                cur.execute(
                    "UPDATE model_profiles SET name=?, label=?, kind=?, vision=?, updated_at=?,"
                    " updated_by=?, enabled=1 WHERE id=?",
                    (name, label, kind, int(bool(vision)), now, updated_by, existing["id"]),
                )
        return get_model_profile(db, existing["id"]) or {}

    pid = gen_id("mp_")
    has_default = get_default_model_profile(db, scope, owner_id) is not None
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO model_profiles (id, scope, owner_id, name, preset, label, kind, base_url,"
            " api_key_enc, api_key_hint, models_json, fast_model, strong_model, vision, vision_ok,"
            " enabled, is_default, created_at, updated_at, updated_by)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,1,?,?,?,?)",
            (pid, scope, owner_id, name or label or preset, preset, label, kind, base_url,
             api_key_enc, api_key_hint, json.dumps(list(models), ensure_ascii=False),
             fast_model, strong_model, int(bool(vision)), 0 if has_default else 1,
             now, now, updated_by),
        )
    return get_model_profile(db, pid) or {}


def set_default_model_profile(db: Database, profile_id: str) -> dict | None:
    profile = get_model_profile(db, profile_id)
    if not profile:
        return None
    with db.tx() as cur:
        cur.execute("UPDATE model_profiles SET is_default = 0 WHERE scope = ? AND owner_id = ?",
                    (profile["scope"], profile.get("owner_id", "")))
        cur.execute("UPDATE model_profiles SET is_default = 1 WHERE id = ?", (profile_id,))
    return get_model_profile(db, profile_id)


def mark_model_profile_tested(db: Database, profile_id: str, *, vision_ok: bool,
                              tested_models: list[str], fingerprint: str) -> dict | None:
    with db.tx() as cur:
        cur.execute(
            "UPDATE model_profiles SET vision_ok=?, tested_at=?, tested_models_json=?,"
            " tested_fingerprint=? WHERE id=?",
            (1 if vision_ok else 0, now_iso() if vision_ok else "",
             json.dumps(list(tested_models), ensure_ascii=False),
             fingerprint if vision_ok else "", profile_id),
        )
    return get_model_profile(db, profile_id)


def delete_model_profile(db: Database, profile_id: str) -> bool:
    with db.tx() as cur:
        cur.execute("DELETE FROM model_profiles WHERE id = ?", (profile_id,))
        return cur.rowcount > 0


def upsert_model_config(db: Database, *, scope: str, owner_id: str = "", preset: str, label: str,
                        kind: str, base_url: str, api_key_enc: str, api_key_hint: str,
                        models: list[str], fast_model: str, strong_model: str,
                        vision: bool = True, updated_by: str = "") -> dict:
    """旧接口的兼容实现：写入该作用域的默认档案（没有就新建）。"""
    existing = get_default_model_profile(db, scope, owner_id)
    return save_model_profile(
        db, profile_id=(existing or {}).get("id", ""), scope=scope, owner_id=owner_id,
        name=(existing or {}).get("name") or label or "默认", preset=preset, label=label,
        kind=kind, base_url=base_url, api_key_enc=api_key_enc, api_key_hint=api_key_hint,
        models=models, fast_model=fast_model, strong_model=strong_model, vision=vision,
        updated_by=updated_by,
    )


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
    """旧接口语义：清除该作用域的全部档案（历史版本保留）。"""
    with db.tx() as cur:
        cur.execute("DELETE FROM model_profiles WHERE scope = ? AND owner_id = ?", (scope, owner_id))
        removed = cur.rowcount
        cur.execute("DELETE FROM model_configs WHERE scope = ? AND owner_id = ?", (scope, owner_id))
        return removed > 0


# ---------------------------------------------------------------------------
# 视频资产
# ---------------------------------------------------------------------------
def create_video(db: Database, *, tenant_id: str, user_id: str, name: str, rel_path: str,
                 size_bytes: int, probe: dict, notes: list[str] | None = None,
                 video_id: str = "", storage_key: str = "", sha256: str = "",
                 media_kind: str = "video", media_meta: dict | None = None) -> dict:
    video_id = video_id or gen_id("v_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO videos (id, tenant_id, user_id, name, rel_path, size_bytes, duration_s,"
            " fps, width, height, n_frames, notes_json, storage_key, sha256, media_kind,"
            " media_meta_json, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (video_id, tenant_id, user_id, name, rel_path, int(size_bytes),
             float(probe.get("duration_s") or 0), float(probe.get("fps") or 0),
             int(probe.get("width") or 0), int(probe.get("height") or 0),
             int(probe.get("n_frames") or 0),
             json.dumps(notes or [], ensure_ascii=False), storage_key, sha256,
             media_kind, json.dumps(media_meta or {}, ensure_ascii=False), now_iso()),
        )
    return get_video(db, tenant_id, video_id) or {}


def get_video(db: Database, tenant_id: str, video_id: str, user_id: str | None = None) -> dict | None:
    """`user_id` 非空时按所有者收窄（007 用户级隔离）；内部任务执行可省略。"""
    sql = "SELECT * FROM videos WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL"
    params: tuple = (video_id, tenant_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    return row_to_dict(db.one(sql, params)) or None


def list_videos(db: Database, tenant_id: str, user_id: str | None = None, *,
                media_kind: str | None = "video") -> list[dict]:
    """默认只列视频；图像是并行分析的输入，不混进视频选择器。

    `media_kind=None` 表示两种媒体都要（管理/统计用途）。
    """
    sql = """
        SELECT v.*, (SELECT COUNT(*) FROM tasks k WHERE k.video_id = v.id AND k.deleted_at IS NULL) AS task_count
        FROM videos v WHERE v.tenant_id = ? AND v.deleted_at IS NULL
    """
    params: tuple = (tenant_id,)
    if user_id is not None:
        sql += " AND v.user_id = ?"
        params += (user_id,)
    if media_kind is not None:
        sql += " AND v.media_kind = ?"
        params += (media_kind,)
    sql += " ORDER BY v.created_at DESC"
    rows = db.query(sql, params)
    out = []
    for r in rows:
        d = dict(r)
        d["notes"] = loads(d.pop("notes_json", "[]"), [])
        try:
            d["media_meta"] = loads(d.pop("media_meta_json", "{}"), {})
        except (TypeError, ValueError):
            d["media_meta"] = {}
        out.append(d)
    return out


def soft_delete_video(db: Database, tenant_id: str, video_id: str, user_id: str | None = None) -> bool:
    sql = "UPDATE videos SET deleted_at = ? WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL"
    params: tuple = (now_iso(), video_id, tenant_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    with db.tx() as cur:
        cur.execute(sql, params)
        changed = cur.rowcount > 0
    if changed:
        try:
            from ..retrieval import repo as retrieval_repo
            retrieval_repo.tombstone_video(
                db, tenant_id=tenant_id, video_id=video_id, user_id=user_id
            )
        except Exception:  # noqa: BLE001 - 检索失效是尽力而为，不能回滚删除
            pass
    return changed


def set_video_path(db: Database, video_id: str, rel_path: str, *, sha256: str = "") -> None:
    with db.tx() as cur:
        if sha256:
            cur.execute("UPDATE videos SET rel_path = ?, sha256 = ? WHERE id = ?",
                        (rel_path, sha256, video_id))
        else:
            cur.execute("UPDATE videos SET rel_path = ? WHERE id = ?", (rel_path, video_id))


def update_video_storage(db: Database, video_id: str, *, storage_key: str, sha256: str) -> None:
    with db.tx() as cur:
        cur.execute("UPDATE videos SET storage_key = ?, sha256 = ? WHERE id = ?",
                    (storage_key, sha256, video_id))


def update_video_metadata(db: Database, tenant_id: str, user_id: str, video_id: str,
                          patch: dict) -> dict | None:
    """更新点位/拍摄时间元数据（只允许白名单列；作用域内不存在返回 None）。"""
    allowed = ("camera_id", "site_id", "capture_time", "timezone")
    fields = {k: str(v or "")[:200] for k, v in patch.items() if k in allowed}
    if fields:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with db.tx() as cur:
            cur.execute(
                f"UPDATE videos SET {assignments} WHERE id = ? AND tenant_id = ?"
                " AND user_id = ? AND deleted_at IS NULL",
                (*fields.values(), video_id, tenant_id, user_id),
            )
    return get_video(db, tenant_id, video_id, user_id)


def update_video_ingest(db: Database, tenant_id: str, user_id: str, video_id: str,
                        patch: dict) -> dict | None:
    """056 US1：写入媒体溯源/入库状态列（V36 加法列，白名单；双收窄同形 None）。

    与 update_video_metadata（仅相机字段）分离：入库归一化口径独立演进。
    原件不可变——这里只改溯源/状态列，绝不改 sha256（恒原件哈希）。
    """
    allowed = ("source_container", "content_type", "ingest_status", "normalized_key",
               "analysis_key", "audio_status", "timebase_id")
    fields = {k: str(v or "")[:200] for k, v in patch.items() if k in allowed}
    if fields:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with db.tx() as cur:
            cur.execute(
                f"UPDATE videos SET {assignments} WHERE id = ? AND tenant_id = ?"
                " AND user_id = ? AND deleted_at IS NULL",
                (*fields.values(), video_id, tenant_id, user_id),
            )
    return get_video(db, tenant_id, video_id, user_id)


def update_video_count(db: Database, tenant_id: str, user_id: str, video_id: str, *,
                       n_frames: int, duration_s: float, fps: float) -> dict | None:
    """056 US1：后台精确计数完成后更新帧数/时长/帧率（快探值→精确值）。

    口径：`duration_s = n_frames / fps`（宪法时间基准，不用容器时长）；
    任一值非正则**不写**（保留快探值，诚实降级），返回当前行。
    双方言（? 占位符由 db 层转 %s）+ tenant/user 双收窄，越权/不存在同形 None。
    """
    if int(n_frames) <= 0 or float(fps) <= 0 or float(duration_s) <= 0:
        return get_video(db, tenant_id, video_id, user_id)
    with db.tx() as cur:
        cur.execute(
            "UPDATE videos SET n_frames = ?, duration_s = ?, fps = ?"
            " WHERE id = ? AND tenant_id = ? AND user_id = ? AND deleted_at IS NULL",
            (int(n_frames), float(duration_s), float(fps), video_id, tenant_id, user_id),
        )
    return get_video(db, tenant_id, video_id, user_id)


def list_videos_all(db: Database) -> list[dict]:
    """跨租户列出视频（**仅供迁移/GC 命令**；接口层不得调用）。"""
    return [dict(r) for r in db.query("SELECT * FROM videos WHERE deleted_at IS NULL")]



# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------
def create_task(db: Database, *, tenant_id: str, user_id: str, video_id: str, mode: str,
                concern: str, pack: str, strictness: str, lang: str,
                model_source: str, model_label: str, model_fast: str, model_strong: str,
                model_profile_id: str = "", idempotency_key: str = "",
                dedupe_hash: str = "", params: str = "") -> dict:
    task_id = gen_id("task_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO tasks (id, tenant_id, user_id, video_id, mode, concern, pack, strictness, lang,"
            " status, model_source, model_label, model_profile_id, model_fast, model_strong,"
            " idempotency_key, dedupe_hash, params, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,'queued',?,?,?,?,?,?,?,?,?)",
            (task_id, tenant_id, user_id, video_id, mode, concern, pack, strictness, lang,
             model_source, model_label, model_profile_id, model_fast, model_strong,
             idempotency_key, dedupe_hash, params, now_iso()),
        )
    return get_task(db, tenant_id, task_id, user_id=user_id) or {}


# -- 区域预设（014 zone_intrusion；按 tenant+user+video 隔离） -----------------

def list_zone_presets(db: Database, *, tenant_id: str, user_id: str, video_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM zone_presets WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
        " AND deleted_at IS NULL ORDER BY created_at DESC",
        (tenant_id, user_id, video_id),
    )
    out = []
    for r in rows:
        d = row_to_dict(r) or {}
        d["polygon"] = json.loads(d.get("polygon") or "[]")
        out.append(d)
    return out


def create_zone_preset(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                       name: str, polygon: list, params: dict | None = None) -> dict:
    existing = db.one(
        "SELECT id FROM zone_presets WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
        " AND name = ? AND deleted_at IS NULL",
        (tenant_id, user_id, video_id, name),
    )
    if existing:
        return {}
    preset_id = gen_id("zone_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO zone_presets (id, tenant_id, user_id, video_id, name, polygon,"
            " params, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (preset_id, tenant_id, user_id, video_id, name,
             json.dumps(polygon, ensure_ascii=False),
             json.dumps(params or {}, ensure_ascii=False), now_iso()),
        )
    row = db.one("SELECT * FROM zone_presets WHERE id = ?", (preset_id,))
    d = row_to_dict(row) or {}
    d["polygon"] = json.loads(d.get("polygon") or "[]")
    return d


def delete_zone_preset(db: Database, *, tenant_id: str, user_id: str,
                       preset_id: str) -> bool:
    sql = ("UPDATE zone_presets SET deleted_at = ? WHERE id = ? AND tenant_id = ?"
           " AND user_id = ? AND deleted_at IS NULL")
    with db.tx() as cur:
        cur.execute(sql, (now_iso(), preset_id, tenant_id, user_id))
        return cur.rowcount > 0


def get_task(db: Database, tenant_id: str, task_id: str, user_id: str | None = None,
             *, include_deleted: bool = False) -> dict | None:
    sql = "SELECT * FROM tasks WHERE id = ? AND tenant_id = ?"
    params: tuple = (task_id, tenant_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    if not include_deleted:
        sql += " AND deleted_at IS NULL"
    return row_to_dict(db.one(sql, params)) or None


def list_tasks(db: Database, tenant_id: str, limit: int = 200,
               user_id: str | None = None) -> list[dict]:
    sql = "SELECT * FROM tasks WHERE tenant_id = ? AND deleted_at IS NULL"
    params: tuple = (tenant_id,)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params += (limit,)
    rows = db.query(sql, params)
    return [dict(r) for r in rows]


def soft_delete_task(db: Database, tenant_id: str, task_id: str,
                     user_id: str | None = None) -> bool:
    """把任务标记为已删除：所有读接口按 `deleted_at` 过滤（等价于不存在）。"""
    sql = "UPDATE tasks SET deleted_at = ? WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL"
    params: tuple = (now_iso(), task_id, tenant_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    with db.tx() as cur:
        cur.execute(sql, params)
        changed = cur.rowcount > 0
    if changed:
        try:
            from ..retrieval import repo as retrieval_repo
            retrieval_repo.tombstone_task(
                db, tenant_id=tenant_id, task_id=task_id, user_id=user_id
            )
        except Exception:  # noqa: BLE001 - 检索失效是尽力而为，不能回滚删除
            pass
    return changed


def purge_task_content(db: Database, tenant_id: str, task_id: str) -> None:
    """删除任务级内容（台账/处置/报告追加）。任务行本身留作墓碑，审计不在此列。"""
    with db.tx() as cur:
        cur.execute("DELETE FROM llm_calls WHERE tenant_id = ? AND task_id = ?", (tenant_id, task_id))
        cur.execute("DELETE FROM event_dispositions WHERE tenant_id = ? AND task_id = ?",
                    (tenant_id, task_id))
        cur.execute("DELETE FROM report_appends WHERE tenant_id = ? AND task_id = ?",
                    (tenant_id, task_id))
    try:
        from ..evidence import store as evidence_store

        evidence_store.delete_for_task(db, tenant_id, task_id)
    except Exception:  # noqa: BLE001 - 旧库/依赖损坏不应让删除事务半途抛错
        pass


def update_task(db: Database, task_id: str, **fields) -> None:
    allowed = {"status", "error", "exit_code", "run_dir", "started_at", "ended_at",
               "cancel_requested", "calls", "input_tokens", "output_tokens",
               "storage_prefix", "artifacts_manifest_json", "quota_overrun",
               "idempotency_key", "dedupe_hash", "attempts", "lease_owner",
               "lease_until", "heartbeat_at"}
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


def set_task_manifest(db: Database, task_id: str, *, storage_prefix: str, manifest: dict) -> None:
    update_task(db, task_id, storage_prefix=storage_prefix,
                artifacts_manifest_json=json.dumps(manifest, ensure_ascii=False))


def mark_quota_overrun(db: Database, task_id: str) -> None:
    update_task(db, task_id, quota_overrun=1)


def queued_before(db: Database, tenant_id: str, task_id: str) -> int:
    """队列位次（同租户内我前面还有几个排队中的任务）。"""
    row = db.one(
        "SELECT COUNT(*) AS n FROM tasks WHERE tenant_id = ? AND status = 'queued' AND created_at <"
        " (SELECT created_at FROM tasks WHERE id = ?)", (tenant_id, task_id))
    return int(row["n"]) if row else 0


def task_status(db: Database, tenant_id: str, task_id: str, user_id: str | None = None) -> str:
    """任务状态（读接口用；带 user_id 时按用户收窄，跨用户返回空串）。"""
    sql = "SELECT status FROM tasks WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL"
    params: tuple = (task_id, tenant_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    row = db.one(sql, params)
    return str(row["status"]) if row else ""


def video_name(db: Database, video_id: str) -> str:
    row = db.one("SELECT name FROM videos WHERE id = ?", (video_id,))
    return str(row["name"]) if row else ""


def video_fields(db: Database, video_id: str) -> dict:
    row = db.one("SELECT name, duration_s, fps, width, height, n_frames FROM videos WHERE id = ?",
                 (video_id,))
    return row_to_dict(row)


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
# 对象存储清单（003 收口）
# ---------------------------------------------------------------------------
def upsert_storage_object(db: Database, *, tenant_id: str, user_id: str, kind: str,
                          object_key: str, size_bytes: int = 0, sha256: str = "",
                          content_type: str = "", task_id: str = "", video_id: str = "") -> dict:
    row = db.one("SELECT * FROM storage_objects WHERE object_key = ?", (object_key,))
    if row:
        with db.tx() as cur:
            cur.execute(
                "UPDATE storage_objects SET tenant_id=?, user_id=?, task_id=?, video_id=?, kind=?,"
                " size_bytes=?, sha256=?, content_type=? WHERE object_key=?",
                (tenant_id, user_id, task_id, video_id, kind, int(size_bytes), sha256,
                 content_type, object_key),
            )
    else:
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO storage_objects (id, tenant_id, user_id, task_id, video_id, kind,"
                " object_key, size_bytes, sha256, content_type, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (gen_id("so_"), tenant_id, user_id, task_id, video_id, kind, object_key,
                 int(size_bytes), sha256, content_type, now_iso()),
            )
    return row_to_dict(db.one("SELECT * FROM storage_objects WHERE object_key = ?", (object_key,)))


def get_storage_object(db: Database, object_key: str, *, tenant_id: str = "",
                       user_id: str = "") -> dict | None:
    sql = "SELECT * FROM storage_objects WHERE object_key = ? AND deleted_at IS NULL"
    params: tuple = (object_key,)
    if tenant_id:
        sql += " AND tenant_id = ?"
        params += (tenant_id,)
    if user_id:
        sql += " AND user_id = ?"
        params += (user_id,)
    return row_to_dict(db.one(sql, params)) or None


def list_storage_objects(db: Database, *, tenant_id: str, user_id: str = "",
                         task_id: str = "", video_id: str = "") -> list[dict]:
    sql = "SELECT * FROM storage_objects WHERE tenant_id = ? AND deleted_at IS NULL"
    params: list = [tenant_id]
    for column, value in (("user_id", user_id), ("task_id", task_id), ("video_id", video_id)):
        if value:
            sql += f" AND {column} = ?"
            params.append(value)
    sql += " ORDER BY created_at"
    return [dict(r) for r in db.query(sql, tuple(params))]


def soft_delete_storage_object(db: Database, object_key: str) -> None:
    with db.tx() as cur:
        cur.execute("UPDATE storage_objects SET deleted_at = ? WHERE object_key = ? AND deleted_at IS NULL",
                    (now_iso(), object_key))


def storage_bytes_for_tasks(db: Database, task_ids: list[str]) -> int:
    if not task_ids:
        return 0
    marks = ",".join("?" for _ in task_ids)
    row = db.one(f"SELECT COALESCE(SUM(size_bytes),0) AS n FROM storage_objects"
                 f" WHERE deleted_at IS NULL AND task_id IN ({marks})", tuple(task_ids))
    return int((dict(row) if row else {}).get("n") or 0)


# ---------------------------------------------------------------------------
# 幂等键（003 收口）
# ---------------------------------------------------------------------------
def get_idempotency(db: Database, tenant_id: str, user_id: str, key: str) -> dict | None:
    return row_to_dict(db.one(
        "SELECT * FROM idempotency_keys WHERE tenant_id = ? AND user_id = ? AND key = ?",
        (tenant_id, user_id, key))) or None


def put_idempotency(db: Database, *, tenant_id: str, user_id: str, key: str,
                    request_hash: str, task_id: str, expires_at: str) -> dict:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO idempotency_keys (id, tenant_id, user_id, key, request_hash, task_id,"
            " created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)"
            " ON CONFLICT(tenant_id, user_id, key) DO UPDATE SET"
            " request_hash = excluded.request_hash, task_id = excluded.task_id,"
            " created_at = excluded.created_at, expires_at = excluded.expires_at",
            (gen_id("idem_"), tenant_id, user_id, key, request_hash, task_id,
             now_iso(), expires_at),
        )
    return get_idempotency(db, tenant_id, user_id, key) or {}


def delete_expired_idempotency(db: Database, now: str) -> int:
    with db.tx() as cur:
        cur.execute("DELETE FROM idempotency_keys WHERE expires_at < ?", (now,))
        return cur.rowcount


def find_dedupe_task(db: Database, tenant_id: str, user_id: str, dedupe_hash: str,
                     since: str) -> dict | None:
    """服务端指纹去重：只在 queued/running/succeeded 内匹配（失败/取消允许重提）。"""
    if not dedupe_hash:
        return None
    return row_to_dict(db.one(
        "SELECT * FROM tasks WHERE tenant_id = ? AND user_id = ? AND dedupe_hash = ?"
        " AND status IN ('queued','running','succeeded') AND deleted_at IS NULL"
        " AND created_at >= ? ORDER BY created_at DESC LIMIT 1",
        (tenant_id, user_id, dedupe_hash, since))) or None


# ---------------------------------------------------------------------------
# worker 心跳与租约（003 收口）
# ---------------------------------------------------------------------------
def upsert_worker_heartbeat(db: Database, *, worker_id: str, kind: str = "worker",
                            meta: dict | None = None) -> None:
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO worker_heartbeats (id, kind, started_at, heartbeat_at, meta_json)"
            " VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET heartbeat_at = excluded.heartbeat_at,"
            " meta_json = excluded.meta_json",
            (worker_id, kind, ts, ts, json.dumps(meta or {}, ensure_ascii=False)),
        )


def latest_worker_heartbeat(db: Database, kind: str = "worker") -> dict | None:
    return row_to_dict(db.one(
        "SELECT * FROM worker_heartbeats WHERE kind = ? ORDER BY heartbeat_at DESC LIMIT 1",
        (kind,))) or None


def claim_next_task(db: Database, *, worker_id: str, lease_seconds: int,
                    default_concurrency: int = 2) -> dict | None:
    """原子领取一个 queued 任务；没有可领取的返回 None。

    - PG：`FOR UPDATE SKIP LOCKED`，多 worker 不会重复领取；
    - SQLite：`BEGIN IMMEDIATE` 先拿写锁，同一时刻只有一个领取者。
    - 租户并发：`tenants.max_running_tasks`（0 = 不限；缺省用 `default_concurrency`）。
    """
    now = now_iso()
    deadline = _plus_seconds_iso(lease_seconds)
    for _ in range(3):
        try:
            with db.tx() as cur:
                if db.dialect == "postgresql":
                    cur.execute(
                        "SELECT t.* FROM tasks t JOIN tenants n ON n.id = t.tenant_id"
                        " JOIN users u ON u.id = t.user_id"
                        " WHERE t.status = 'queued' AND t.deleted_at IS NULL"
                        " AND (COALESCE(n.max_running_tasks, ?) = 0 OR"
                        "      (SELECT COUNT(*) FROM tasks r WHERE r.tenant_id = t.tenant_id"
                        "       AND r.status = 'running') < COALESCE(n.max_running_tasks, ?))"
                        " AND (u.max_running_tasks = 0 OR"
                        "      (SELECT COUNT(*) FROM tasks ru WHERE ru.user_id = t.user_id"
                        "       AND ru.status = 'running') < u.max_running_tasks)"
                        " ORDER BY t.created_at LIMIT 1 FOR UPDATE OF t SKIP LOCKED",
                        (default_concurrency, default_concurrency),
                    )
                else:
                    cur.execute(
                        "SELECT t.* FROM tasks t JOIN tenants n ON n.id = t.tenant_id"
                        " JOIN users u ON u.id = t.user_id"
                        " WHERE t.status = 'queued' AND t.deleted_at IS NULL"
                        " AND (COALESCE(n.max_running_tasks, ?) = 0 OR"
                        "      (SELECT COUNT(*) FROM tasks r WHERE r.tenant_id = t.tenant_id"
                        "       AND r.status = 'running') < COALESCE(n.max_running_tasks, ?))"
                        " AND (u.max_running_tasks = 0 OR"
                        "      (SELECT COUNT(*) FROM tasks ru WHERE ru.user_id = t.user_id"
                        "       AND ru.status = 'running') < u.max_running_tasks)"
                        " ORDER BY t.created_at LIMIT 1",
                        (default_concurrency, default_concurrency),
                    )
                row = cur.fetchone()
                if not row:
                    return None
                task = dict(row)
                cur.execute(
                    "UPDATE tasks SET status='running', lease_owner=?, lease_until=?,"
                    " heartbeat_at=?, started_at=COALESCE(started_at, ?), error=''"
                    " WHERE id=? AND status='queued'",
                    (worker_id, deadline, now, now, task["id"]),
                )
                if cur.rowcount != 1:
                    continue
            task.update({"status": "running", "lease_owner": worker_id,
                         "lease_until": deadline, "heartbeat_at": now,
                         "started_at": task.get("started_at") or now})
            return task
        except Exception:
            # SQLite 的写锁竞争：重试即可；PG 的序列化失败同理。
            continue
    return None


def renew_lease(db: Database, task_id: str, worker_id: str, lease_seconds: int) -> bool:
    """续租；只有当前持有者能续（fencing）。"""
    with db.tx() as cur:
        cur.execute(
            "UPDATE tasks SET lease_until=?, heartbeat_at=? WHERE id=? AND status='running'"
            " AND lease_owner=?",
            (_plus_seconds_iso(lease_seconds), now_iso(), task_id, worker_id),
        )
        return cur.rowcount == 1


def release_expired_leases(db: Database, *, max_attempts: int = 2) -> dict:
    """把过期租约的任务重排或置失败；返回 `{requeued: [...], failed: [...]}`。

    **不允许幽灵运行**：只要租约过期，旧 worker 再写终态也会因 `lease_owner`
    不匹配而被拒绝（见 `finish_task_if_owner`）。
    """
    now = now_iso()
    rows = db.query(
        "SELECT * FROM tasks WHERE status='running' AND lease_until IS NOT NULL"
        " AND lease_until < ?", (now,))
    requeued, failed = [], []
    for raw in rows:
        task = dict(raw)
        attempts = int(task.get("attempts") or 0)
        if attempts + 1 < max_attempts:
            with db.tx() as cur:
                cur.execute(
                    "UPDATE tasks SET status='queued', attempts=?, lease_owner='',"
                    " lease_until=NULL, heartbeat_at=NULL, started_at=NULL"
                    " WHERE id=? AND status='running' AND lease_owner=?",
                    (attempts + 1, task["id"], task.get("lease_owner") or ""),
                )
                if cur.rowcount == 1:
                    requeued.append(task["id"])
        else:
            with db.tx() as cur:
                cur.execute(
                    "UPDATE tasks SET status='failed', attempts=?, error=?, ended_at=?,"
                    " lease_owner='', lease_until=NULL WHERE id=? AND status='running'"
                    " AND lease_owner=?",
                    (attempts + 1, "lease_expired", now, task["id"], task.get("lease_owner") or ""),
                )
                if cur.rowcount == 1:
                    failed.append(task["id"])
    return {"requeued": requeued, "failed": failed}


def finish_task_if_owner(db: Database, task_id: str, worker_id: str, **fields) -> bool:
    """带 fencing 的终态写入：租约已被别人接管时拒绝写。"""
    allowed = {"status", "error", "exit_code", "run_dir", "ended_at", "calls",
               "input_tokens", "output_tokens", "storage_prefix", "artifacts_manifest_json"}
    sets, params = [], []
    for key, value in fields.items():
        if key in allowed:
            sets.append(f"{key} = ?")
            params.append(value)
    if not sets:
        return False
    sets.extend(["lease_owner = ''", "lease_until = NULL"])
    params.extend([task_id, worker_id])
    with db.tx() as cur:
        cur.execute(
            f"UPDATE tasks SET {', '.join(sets)} WHERE id = ? AND lease_owner = ?",
            tuple(params),
        )
        return cur.rowcount == 1


def _plus_seconds_iso(seconds: int) -> str:
    from datetime import datetime, timedelta

    return (datetime.now().astimezone() + timedelta(seconds=int(seconds))).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 用量（003 收口）
# ---------------------------------------------------------------------------
def usage_between(db: Database, *, tenant_id: str, user_id: str | None = None,
                  from_iso: str, to_iso: str) -> dict:
    """按 `llm_calls` 逐笔台账 + 任务表聚合。计数器与台账不一致时以台账为准。"""
    where = ["k.tenant_id = ?", "k.created_at >= ?", "k.created_at <= ?", "k.deleted_at IS NULL"]
    params: list = [tenant_id, from_iso, to_iso]
    if user_id:
        where.append("k.user_id = ?")
        params.append(user_id)
    cond = " AND ".join(where)
    task_row = db.one(
        f"SELECT COUNT(*) AS total,"
        f" SUM(CASE WHEN k.status='succeeded' THEN 1 ELSE 0 END) AS succeeded,"
        f" SUM(CASE WHEN k.status='failed' THEN 1 ELSE 0 END) AS failed,"
        f" SUM(CASE WHEN k.status='canceled' THEN 1 ELSE 0 END) AS canceled"
        f" FROM tasks k WHERE {cond}", tuple(params))
    tasks = dict(task_row) if task_row else {}
    video_row = db.one(
        f"SELECT COALESCE(SUM(v.duration_s),0) AS secs FROM tasks k"
        f" JOIN videos v ON v.id = k.video_id WHERE {cond}", tuple(params))
    call_row = db.one(
        f"SELECT COUNT(*) AS total,"
        f" SUM(CASE WHEN c.cached=1 THEN 1 ELSE 0 END) AS cached,"
        f" SUM(CASE WHEN c.ok=0 THEN 1 ELSE 0 END) AS failed,"
        f" COALESCE(SUM(c.input_tokens),0) AS input_tokens,"
        f" COALESCE(SUM(c.output_tokens),0) AS output_tokens,"
        f" COALESCE(SUM(CASE WHEN c.cached=0 THEN c.latency_s ELSE 0 END),0) AS lat_sum,"
        f" SUM(CASE WHEN c.cached=0 THEN 1 ELSE 0 END) AS lat_n"
        f" FROM llm_calls c JOIN tasks k ON k.id = c.task_id WHERE {cond}", tuple(params))
    calls = dict(call_row) if call_row else {}
    lat_n = int(calls.get("lat_n") or 0)
    p95 = None
    if lat_n:
        # p95 取第 ceil(0.95*n) 个（与 observability 口径一致）
        import math

        offset = max(0, math.ceil(0.95 * lat_n) - 1)
        row = db.one(
            f"SELECT c.latency_s AS v FROM llm_calls c JOIN tasks k ON k.id = c.task_id"
            f" WHERE {cond} AND c.cached = 0 ORDER BY c.latency_s LIMIT 1 OFFSET ?",
            tuple(params + [offset]))
        p95 = round(float((dict(row) if row else {}).get("v") or 0), 2) if row else None
    return {
        "tasks": {
            "total": int(tasks.get("total") or 0),
            "succeeded": int(tasks.get("succeeded") or 0),
            "failed": int(tasks.get("failed") or 0),
            "canceled": int(tasks.get("canceled") or 0),
        },
        "video_seconds": round(float((dict(video_row) if video_row else {}).get("secs") or 0), 1),
        "calls": {
            "total": int(calls.get("total") or 0),
            "cached": int(calls.get("cached") or 0),
            "failed": int(calls.get("failed") or 0),
        },
        "tokens": {"input": int(calls.get("input_tokens") or 0),
                   "output": int(calls.get("output_tokens") or 0)},
        "latency_s": {"avg": round(float(calls.get("lat_sum") or 0) / lat_n, 2) if lat_n else None,
                      "p95": p95},
    }


def tenant_call_total(db: Database, tenant_id: str) -> int:
    row = db.one("SELECT COALESCE(SUM(CASE WHEN cached=0 THEN 1 ELSE 0 END),0) AS n"
                 " FROM llm_calls WHERE tenant_id = ?", (tenant_id,))
    return int((dict(row) if row else {}).get("n") or 0)


def reconcile_tenant_calls(db: Database, tenant_id: str) -> int:
    """用逐笔台账**覆盖**计数器（而不是累加）：重复读台账/重试都不会翻倍计费。"""
    total = tenant_call_total(db, tenant_id)
    with db.tx() as cur:
        cur.execute("UPDATE tenants SET calls_used = ? WHERE id = ?", (total, tenant_id))
    return total


def running_count(db: Database, tenant_id: str) -> int:
    row = db.one("SELECT COUNT(*) AS n FROM tasks WHERE tenant_id = ? AND status='running'"
                 " AND deleted_at IS NULL", (tenant_id,))
    return int((dict(row) if row else {}).get("n") or 0)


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


def count_recent_login_failures(db: Database, *, ip: str, username: str,
                                since_iso: str) -> tuple[int, int]:
    """返回窗口内 `(同 IP 失败数, 同账号失败数)`。

    直接复用追加式审计表，不新增表：登录失败本来就必须审计（FR-011），
    再写一张计数表会出现两套事实。SQL 只用 CASE/SUM，SQLite 与 PostgreSQL 同义。
    """
    row = db.one(
        "SELECT"
        " COALESCE(SUM(CASE WHEN ip = ? THEN 1 ELSE 0 END), 0) AS ip_n,"
        " COALESCE(SUM(CASE WHEN target = ? THEN 1 ELSE 0 END), 0) AS user_n"
        " FROM audit WHERE action = 'login' AND result = 'rejected' AND ts >= ?",
        (ip, username, since_iso),
    )
    data = dict(row) if row else {}
    return int(data.get("ip_n") or 0), int(data.get("user_n") or 0)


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


# ---------------------------------------------------------------------------
# 会话与消息（005 原型 S2/S3）
# ---------------------------------------------------------------------------
def create_conversation(db: Database, *, tenant_id: str, user_id: str, title: str = "") -> dict:
    cid = gen_id("c_")
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO conversations (id, tenant_id, user_id, title, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?)",
            (cid, tenant_id, user_id, title[:120], ts, ts),
        )
    return get_conversation(db, tenant_id, user_id, cid) or {}


def get_conversation(db: Database, tenant_id: str, user_id: str, conv_id: str) -> dict | None:
    """会话读取**必须同时带租户与用户**：同一租户内同事之间也不可见（个人工作台）。"""
    row = db.one("SELECT * FROM conversations WHERE id = ? AND tenant_id = ? AND user_id = ?",
                 (conv_id, tenant_id, user_id))
    return dict(row) if row else None


def list_conversations(db: Database, tenant_id: str, user_id: str, *, limit: int = 100) -> list[dict]:
    rows = db.query(
        "SELECT * FROM conversations WHERE tenant_id = ? AND user_id = ? AND archived = 0"
        " ORDER BY updated_at DESC LIMIT ?", (tenant_id, user_id, int(limit)))
    return [dict(r) for r in rows]


def touch_conversation(db: Database, conv_id: str, *, title: str | None = None) -> None:
    if title is None:
        with db.tx() as cur:
            cur.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), conv_id))
    else:
        with db.tx() as cur:
            cur.execute("UPDATE conversations SET updated_at = ?, title = ? WHERE id = ?",
                        (now_iso(), title[:120], conv_id))


def update_conversation(db: Database, conv_id: str, patch: dict) -> None:
    sets, params = [], []
    if "title" in patch:
        sets.append("title = ?")
        params.append(str(patch["title"])[:120])
    if "archived" in patch:
        sets.append("archived = ?")
        params.append(1 if patch["archived"] else 0)
    if not sets:
        return
    sets.append("updated_at = ?")
    params.append(now_iso())
    params.append(conv_id)
    with db.tx() as cur:
        cur.execute(f"UPDATE conversations SET {', '.join(sets)} WHERE id = ?", tuple(params))


def delete_conversation(db: Database, tenant_id: str, user_id: str, conv_id: str) -> bool:
    """物理删除会话及其消息。任务本身不动：任务历史仍可在「历史记录」里管理。"""
    with db.tx() as cur:
        cur.execute("DELETE FROM messages WHERE conversation_id = ? AND tenant_id = ? AND user_id = ?",
                    (conv_id, tenant_id, user_id))
        cur.execute("DELETE FROM conversations WHERE id = ? AND tenant_id = ? AND user_id = ?",
                    (conv_id, tenant_id, user_id))
        return cur.rowcount > 0


def add_message(db: Database, *, conversation_id: str, tenant_id: str, user_id: str,
                role: str, kind: str = "text", text: str = "", payload: dict | None = None,
                task_id: str = "") -> dict:
    mid = gen_id("m_")
    ts = now_iso_us()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO messages (id, conversation_id, tenant_id, user_id, role, kind, text,"
            " payload_json, task_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (mid, conversation_id, tenant_id, user_id, role, kind, text,
             json.dumps(payload or {}, ensure_ascii=False), task_id, ts),
        )
    row = db.one("SELECT * FROM messages WHERE id = ?", (mid,))
    m = dict(row) if row else {}
    if m:
        m["payload"] = loads(m.pop("payload_json", "{}"), {})
    return m


def list_messages(db: Database, conversation_id: str, *, limit: int = 500) -> list[dict]:
    rows = db.query(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at, id LIMIT ?",
        (conversation_id, int(limit)))
    out = []
    for r in rows:
        m = dict(r)
        m["payload"] = loads(m.pop("payload_json", "{}"), {})
        out.append(m)
    return out


def list_recent_messages(db: Database, conversation_id: str, *, limit: int = 8) -> list[dict]:
    """最近 N 条（升序返回）：用于"上一轮说过什么"的判定，不受长对话长度影响。"""
    rows = db.query(
        "SELECT * FROM messages WHERE conversation_id = ? "
        "ORDER BY created_at DESC, id DESC LIMIT ?",
        (conversation_id, int(limit)))
    out = []
    for r in rows:
        m = dict(r)
        m["payload"] = loads(m.pop("payload_json", "{}"), {})
        out.append(m)
    out.reverse()
    return out


def get_message(db: Database, conversation_id: str, message_id: str) -> dict | None:
    row = db.one("SELECT * FROM messages WHERE id = ? AND conversation_id = ?",
                 (message_id, conversation_id))
    if not row:
        return None
    m = dict(row)
    m["payload"] = loads(m.pop("payload_json", "{}"), {})
    return m


def update_message(db: Database, *, conversation_id: str, message_id: str,
                   tenant_id: str, user_id: str, text: str, payload: dict) -> dict | None:
    """Update an assistant placeholder after an async run; ownership is mandatory."""
    with db.tx() as cur:
        cur.execute(
            "UPDATE messages SET text = ?, payload_json = ? WHERE id = ?"
            " AND conversation_id = ? AND tenant_id = ? AND user_id = ?",
            (text, json.dumps(payload, ensure_ascii=False), message_id,
             conversation_id, tenant_id, user_id))
    return get_message(db, conversation_id, message_id)


# ---------------------------------------------------------------------------
# 事件处置
# ---------------------------------------------------------------------------
def upsert_disposition(db: Database, *, tenant_id: str, task_id: str, event_id: str,
                       action: str, note: str, actor: str, user_id: str) -> dict:
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO event_dispositions (id, tenant_id, task_id, event_id, action, note,"
            " actor, user_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(task_id, event_id) DO UPDATE SET action = excluded.action,"
            " note = excluded.note, actor = excluded.actor, user_id = excluded.user_id,"
            " updated_at = excluded.updated_at",
            (gen_id("d_"), tenant_id, task_id, event_id, action, note[:500], actor, user_id, ts, ts),
        )
    row = db.one("SELECT * FROM event_dispositions WHERE task_id = ? AND event_id = ?",
                 (task_id, event_id))
    return dict(row) if row else {}


def list_dispositions(db: Database, tenant_id: str, task_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM event_dispositions WHERE tenant_id = ? AND task_id = ? ORDER BY updated_at DESC",
        (tenant_id, task_id))
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 场景包覆盖（租户级）
# ---------------------------------------------------------------------------
def get_pack_override(db: Database, tenant_id: str, pack: str) -> dict | None:
    row = db.one("SELECT * FROM pack_overrides WHERE tenant_id = ? AND pack = ?", (tenant_id, pack))
    if not row:
        return None
    d = dict(row)
    d["enabled_types"] = loads(d.get("enabled_types", "[]"), [])
    return d


def put_pack_override(db: Database, *, tenant_id: str, pack: str, enabled_types: list[str],
                      updated_by: str) -> dict:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO pack_overrides (tenant_id, pack, enabled_types, updated_at, updated_by)"
            " VALUES (?,?,?,?,?) ON CONFLICT(tenant_id, pack) DO UPDATE SET"
            " enabled_types = excluded.enabled_types, updated_at = excluded.updated_at,"
            " updated_by = excluded.updated_by",
            (tenant_id, pack, json.dumps(enabled_types, ensure_ascii=False), now_iso(), updated_by),
        )
    return get_pack_override(db, tenant_id, pack) or {}


# ---------------------------------------------------------------------------
# 报告追加块（对话表格卡"并入报告"）
# ---------------------------------------------------------------------------
def add_report_append(db: Database, *, tenant_id: str, task_id: str, kind: str,
                      title: str, payload: dict, created_by: str) -> dict:
    """并入报告是**幂等**的：同一份表重复并入不产生第二条（刷新后会重复点）。"""
    raw = json.dumps(payload, ensure_ascii=False)
    existing = db.one(
        "SELECT * FROM report_appends WHERE tenant_id = ? AND task_id = ? AND kind = ?"
        " AND payload_json = ? ORDER BY created_at LIMIT 1", (tenant_id, task_id, kind, raw))
    if existing:
        d = dict(existing)
        d["payload"] = loads(d.pop("payload_json", "{}"), {})
        return d
    aid = gen_id("ra_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO report_appends (id, tenant_id, task_id, kind, title, payload_json,"
            " created_at, created_by) VALUES (?,?,?,?,?,?,?,?)",
            (aid, tenant_id, task_id, kind, title[:200], raw, now_iso(), created_by),
        )
    row = db.one("SELECT * FROM report_appends WHERE id = ?", (aid,))
    d = dict(row) if row else {}
    if d:
        d["payload"] = loads(d.pop("payload_json", "{}"), {})
    return d


def list_report_appends(db: Database, tenant_id: str, task_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM report_appends WHERE tenant_id = ? AND task_id = ? ORDER BY created_at",
        (tenant_id, task_id))
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = loads(d.pop("payload_json", "{}"), {})
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# 游客一次性令牌（007）
# ---------------------------------------------------------------------------
def create_guest_token(db: Database, *, token_hash: str, label: str, tenant_id: str,
                       user_id: str, created_by: str, expires_at: str) -> dict:
    token_id = gen_id("gt_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO guest_tokens (id, token_hash, label, tenant_id, user_id, created_by,"
            " created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (token_id, token_hash, label, tenant_id, user_id, created_by, now_iso(), expires_at),
        )
    return get_guest_token(db, token_id) or {}


def get_guest_token(db: Database, token_id: str) -> dict | None:
    row = db.one(
        "SELECT g.*, u.username, t.name AS tenant_name FROM guest_tokens g"
        " JOIN users u ON u.id = g.user_id JOIN tenants t ON t.id = g.tenant_id"
        " WHERE g.id = ?", (token_id,))
    return row_to_dict(row) or None


def find_guest_token_by_hash(db: Database, token_hash: str) -> dict | None:
    row = db.one(
        "SELECT g.*, u.username, t.name AS tenant_name FROM guest_tokens g"
        " JOIN users u ON u.id = g.user_id JOIN tenants t ON t.id = g.tenant_id"
        " WHERE g.token_hash = ?", (token_hash,))
    return row_to_dict(row) or None


def list_guest_tokens(db: Database, *, limit: int = 100) -> list[dict]:
    rows = db.query(
        "SELECT g.*, u.username, t.name AS tenant_name FROM guest_tokens g"
        " JOIN users u ON u.id = g.user_id JOIN tenants t ON t.id = g.tenant_id"
        " ORDER BY g.created_at DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def revoke_guest_token(db: Database, token_id: str) -> dict | None:
    with db.tx() as cur:
        cur.execute("UPDATE guest_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                    (now_iso(), token_id))
    return get_guest_token(db, token_id)


def redeem_guest_token(db: Database, token_hash: str) -> tuple[dict | None, str]:
    """原子兑换：返回 `(row, reason)`；失败原因只用于服务端日志，接口统一回 invalid。"""
    from datetime import datetime

    row = find_guest_token_by_hash(db, token_hash)
    if not row:
        return None, "not_found"
    if row.get("revoked_at"):
        return None, "revoked"
    if row.get("used_at"):
        return None, "used"
    try:
        expires = datetime.fromisoformat(str(row.get("expires_at") or ""))
        if expires <= datetime.now(expires.tzinfo):
            return None, "expired"
    except ValueError:
        return None, "expired"
    with db.tx() as cur:
        cur.execute(
            "UPDATE guest_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL",
            (now_iso(), row["id"]),
        )
        if cur.rowcount != 1:
            return None, "race"
    return get_guest_token(db, row["id"]), ""


# ---------------------------------------------------------------------------
# 邀请凭证（056 US4 / FR-023）：哈希入库、一次性、可过期可吊销
# ---------------------------------------------------------------------------
def create_invite(db: Database, *, token_hash: str, tenant_id: str, role: str = "member",
                  label: str = "", created_by: str, expires_at: str | None = None) -> dict:
    invite_id = gen_id("inv_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO invite_credentials (id, token_hash, tenant_id, role, label, created_by,"
            " created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (invite_id, token_hash, tenant_id, role, label, created_by, now_iso(), expires_at),
        )
    return get_invite(db, invite_id) or {}


def get_invite(db: Database, invite_id: str) -> dict | None:
    return row_to_dict(db.one("SELECT * FROM invite_credentials WHERE id = ?", (invite_id,))) or None


def find_invite_by_hash(db: Database, token_hash: str) -> dict | None:
    return row_to_dict(db.one(
        "SELECT * FROM invite_credentials WHERE token_hash = ?", (token_hash,))) or None


def list_invites(db: Database, *, limit: int = 100) -> list[dict]:
    return [dict(r) for r in db.query(
        "SELECT * FROM invite_credentials ORDER BY created_at DESC LIMIT ?", (limit,))]


def revoke_invite(db: Database, invite_id: str) -> dict | None:
    with db.tx() as cur:
        cur.execute(
            "UPDATE invite_credentials SET revoked_at = ?"
            " WHERE id = ? AND revoked_at IS NULL AND used_at IS NULL",
            (now_iso(), invite_id))
    return get_invite(db, invite_id)


def redeem_invite(db: Database, token_hash: str, *, redeemed_user_id: str) -> tuple[dict | None, str]:
    """原子兑换（照抄 guest_tokens 模式）：条件 UPDATE + rowcount==1，并发仅一次成功。
    失败原因只用于服务端日志，接口统一 invite_invalid（防探测）。"""
    from datetime import datetime

    row = find_invite_by_hash(db, token_hash)
    if not row:
        return None, "not_found"
    if row.get("revoked_at"):
        return None, "revoked"
    if row.get("used_at"):
        return None, "used"
    exp = row.get("expires_at")
    if exp:
        try:
            if datetime.fromisoformat(str(exp)) <= datetime.now().astimezone():
                return None, "expired"
        except ValueError:
            return None, "expired"
    with db.tx() as cur:
        cur.execute(
            "UPDATE invite_credentials SET used_at = ?, redeemed_user_id = ?"
            " WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL",
            (now_iso(), redeemed_user_id, row["id"]),
        )
        if cur.rowcount != 1:
            return None, "race"
    return get_invite(db, row["id"]), ""


def count_recent_register_failures(db: Database, *, ip: str, since_iso: str) -> int:
    """窗口内同 IP 注册失败数（复用追加式 audit，不建新表；克隆登录锁定模式）。"""
    row = db.one(
        "SELECT COUNT(*) AS n FROM audit WHERE action = 'register' AND result = 'rejected'"
        " AND ip = ? AND ts >= ?", (ip, since_iso))
    return int(dict(row).get("n") or 0) if row else 0


def storage_usage_bytes(db: Database, *, user_id: str) -> int:
    """用户当前存储用量（全 kind、未软删）；无计数器=无漂移/无对账（R6）。"""
    row = db.one(
        "SELECT COALESCE(SUM(size_bytes), 0) AS n FROM storage_objects"
        " WHERE user_id = ? AND deleted_at IS NULL", (user_id,))
    return int(dict(row).get("n") or 0) if row else 0


# ---------------------------------------------------------------------------
# 逐笔模型调用台账（007）
# ---------------------------------------------------------------------------
def replace_llm_calls(db: Database, *, task_id: str, tenant_id: str, user_id: str,
                      entries: list[dict]) -> int:
    """把引擎台账写入库（按任务整体覆盖；重复调用不会翻倍计费）。"""
    if not entries:
        return 0
    with db.tx() as cur:
        cur.execute("DELETE FROM llm_calls WHERE task_id = ?", (task_id,))
        for idx, e in enumerate(entries, start=1):
            cur.execute(
                "INSERT INTO llm_calls (task_id, tenant_id, user_id, seq, ts, stage, model,"
                " prompt_version, window_start, window_end, fps, frames, cached, input_tokens,"
                " output_tokens, latency_s, ok, error, parse_failed, raw_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(task_id, seq) DO UPDATE SET"
                " ts = excluded.ts, stage = excluded.stage, model = excluded.model,"
                " prompt_version = excluded.prompt_version, window_start = excluded.window_start,"
                " window_end = excluded.window_end, fps = excluded.fps, frames = excluded.frames,"
                " cached = excluded.cached, input_tokens = excluded.input_tokens,"
                " output_tokens = excluded.output_tokens, latency_s = excluded.latency_s,"
                " ok = excluded.ok, error = excluded.error, parse_failed = excluded.parse_failed,"
                " raw_json = excluded.raw_json",
                (task_id, tenant_id, user_id, int(e.get("seq") or idx),
                 str(e.get("ts") or ""), str(e.get("stage") or ""), str(e.get("model") or ""),
                 str(e.get("prompt_version") or ""), float(e.get("window_start") or 0),
                 float(e.get("window_end") or 0), int(e.get("fps") or 0),
                 int(e.get("frames") or 0), 1 if e.get("cached") else 0,
                 int(e.get("input_tokens") or 0), int(e.get("output_tokens") or 0),
                 float(e.get("latency_s") or 0), 1 if e.get("ok", True) else 0,
                 str(e.get("error") or "")[:500], 1 if e.get("parse_failed") else 0,
                 json.dumps(e, ensure_ascii=False)),
            )
    return len(entries)


def list_llm_calls(db: Database, task_id: str) -> list[dict]:
    rows = db.query("SELECT * FROM llm_calls WHERE task_id = ? ORDER BY seq, id", (task_id,))
    out = []
    for r in rows:
        d = dict(r)
        d.pop("raw_json", None)
        for key in ("cached", "ok", "parse_failed"):
            d[key] = bool(d.get(key))
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# Agent 运行记录（002 harness）。引擎写 JSONL，主进程导入；导入必须是幂等的，
# 且归属以任务行为准——不能信任子进程文件里的 tenant/user。
# ---------------------------------------------------------------------------
def import_agent_run(db: Database, *, tenant_id: str, user_id: str, task_id: str,
                     payload: dict) -> int:
    """导入子进程 spool；041 幂等追加，旧三表只保留只读 fallback。"""
    from ..agent.harness.runlog import import_agent_run as import_041

    return import_041(db, tenant_id=tenant_id, user_id=user_id, task_id=task_id, payload=payload)


def list_agent_runs(db: Database, tenant_id: str, user_id: str, *,
                    task_id: str = "", role: str = "", limit: int = 20) -> list[dict]:
    from ..agent.harness.runlog import DbRunLog

    return DbRunLog(db).list(
        tenant_id=tenant_id, user_id=user_id, task_id=task_id, role=role, limit=limit,
    )


def get_agent_run(db: Database, tenant_id: str, user_id: str, run_id: str) -> dict | None:
    from ..agent.harness.runlog import DbRunLog

    return DbRunLog(db).get(run_id, tenant_id=tenant_id, user_id=user_id)


def agent_run_counts(db: Database, role: str = "") -> dict:
    from ..agent.harness.runlog import DbRunLog

    return DbRunLog(db).counts(role)


# ---------------------------------------------------------------------------
# 运行时翻译缓存（V32）
#
# 只存**译文**与原文的 sha256 键；平台侧不持有原文副本。
# 租户 + 用户双键：跨用户不共享译文（原文可能含私有对话内容）。
# ---------------------------------------------------------------------------
def get_translation_cache(db: Database, *, tenant_id: str, user_id: str,
                          cache_key: str) -> dict | None:
    row = db.one(
        "SELECT * FROM translation_cache WHERE tenant_id = ? AND user_id = ? AND cache_key = ?",
        (tenant_id, user_id, cache_key),
    )
    return dict(row) if row else None


def put_translation_cache(db: Database, *, tenant_id: str, user_id: str, cache_key: str,
                          provider: str, source_language: str, target_language: str,
                          translated_text: str) -> dict:
    """写入译文缓存。同一键重复写入按最新覆盖（幂等：同键同译文）。"""
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO translation_cache (tenant_id, user_id, cache_key, provider,"
            " source_language, target_language, translated_text, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)"
            " ON CONFLICT (tenant_id, user_id, cache_key) DO UPDATE SET"
            " translated_text = excluded.translated_text,"
            " provider = excluded.provider,"
            " created_at = excluded.created_at",
            (tenant_id, user_id, cache_key, provider, source_language, target_language,
             translated_text, now_iso()),
        )
    return get_translation_cache(db, tenant_id=tenant_id, user_id=user_id,
                                 cache_key=cache_key) or {}


# ---------------------------------------------------------------------------
# 区域多路联合勘查（055）：相机组 / 拓扑边 / 时钟标定 / 融合事件 / 来源佐证
# 内容表一律 tenant_id + user_id 双收窄；取不到返回 None，接口层统一转同形 404。
# 未知时钟偏移 offset_s 恒 NULL（绝不写 0）；对齐三态 shared/measured/unknown。
# ---------------------------------------------------------------------------

def create_region_group(db: Database, *, tenant_id: str, user_id: str,
                        name_zh: str, name_en: str, site_id: str = "",
                        shared_timebase_id: str = "") -> dict:
    group_id = gen_id("rg_")
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO region_groups (group_id, tenant_id, user_id, name_zh, name_en,"
            " site_id, shared_timebase_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (group_id, tenant_id, user_id, name_zh, name_en, site_id or "",
             shared_timebase_id or "", ts, ts),
        )
    return get_region_group(db, tenant_id, group_id, user_id) or {}


def get_region_group(db: Database, tenant_id: str, group_id: str, user_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM region_groups WHERE group_id = ? AND tenant_id = ?"
        " AND user_id = ? AND deleted_at IS NULL",
        (group_id, tenant_id, user_id),
    )
    return row_to_dict(row) if row else None


def list_region_groups(db: Database, *, tenant_id: str, user_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM region_groups WHERE tenant_id = ? AND user_id = ?"
        " AND deleted_at IS NULL ORDER BY created_at DESC",
        (tenant_id, user_id),
    )
    return [row_to_dict(r) for r in rows]


def update_region_group(db: Database, tenant_id: str, user_id: str, group_id: str,
                        patch: dict) -> dict | None:
    allowed = ("name_zh", "name_en", "site_id", "shared_timebase_id")
    fields = {k: str(patch[k]) for k in allowed if k in patch}
    if not get_region_group(db, tenant_id, group_id, user_id):
        return None
    if fields:
        fields["updated_at"] = now_iso()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        with db.tx() as cur:
            cur.execute(
                f"UPDATE region_groups SET {assignments} WHERE group_id = ?"
                " AND tenant_id = ? AND user_id = ? AND deleted_at IS NULL",
                (*fields.values(), group_id, tenant_id, user_id),
            )
    return get_region_group(db, tenant_id, group_id, user_id)


def delete_region_group(db: Database, tenant_id: str, user_id: str, group_id: str) -> bool:
    if not get_region_group(db, tenant_id, group_id, user_id):
        return False
    with db.tx() as cur:
        cur.execute(
            "UPDATE region_groups SET deleted_at = ? WHERE group_id = ?"
            " AND tenant_id = ? AND user_id = ?",
            (now_iso(), group_id, tenant_id, user_id),
        )
    return True


def add_region_camera(db: Database, *, tenant_id: str, user_id: str, group_id: str,
                      camera_id: str, video_id: str = "", display_name_zh: str = "",
                      display_name_en: str = "") -> dict | None:
    if not get_region_group(db, tenant_id, group_id, user_id):
        return None
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO region_group_cameras (group_id, camera_id, video_id,"
            " display_name_zh, display_name_en, tenant_id, user_id)"
            " VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT (group_id, camera_id) DO UPDATE SET"
            " video_id = excluded.video_id, display_name_zh = excluded.display_name_zh,"
            " display_name_en = excluded.display_name_en",
            (group_id, camera_id, video_id or "", display_name_zh or "",
             display_name_en or "", tenant_id, user_id),
        )
    row = db.one(
        "SELECT * FROM region_group_cameras WHERE group_id = ? AND camera_id = ?"
        " AND tenant_id = ? AND user_id = ?",
        (group_id, camera_id, tenant_id, user_id),
    )
    return row_to_dict(row) if row else None


def remove_region_camera(db: Database, tenant_id: str, user_id: str, group_id: str,
                         camera_id: str) -> bool:
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM region_group_cameras WHERE group_id = ? AND camera_id = ?"
            " AND tenant_id = ? AND user_id = ?",
            (group_id, camera_id, tenant_id, user_id),
        )
        return cur.rowcount > 0


def list_region_cameras(db: Database, *, tenant_id: str, user_id: str, group_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM region_group_cameras WHERE group_id = ? AND tenant_id = ?"
        " AND user_id = ? ORDER BY camera_id",
        (group_id, tenant_id, user_id),
    )
    return [row_to_dict(r) for r in rows]


def create_topology_edge(db: Database, *, tenant_id: str, user_id: str, group_id: str,
                         from_camera: str, to_camera: str, min_pass_s: float,
                         max_pass_s: float | None = None, confidence: float = 0.8,
                         source: str = "manual") -> dict:
    if from_camera == to_camera:
        raise ValueError("invalid_topology_edge:self_loop")
    if max_pass_s is not None and float(min_pass_s) > float(max_pass_s):
        raise ValueError("invalid_topology_edge:min_gt_max")
    edge_id = gen_id("edge_")
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO region_topology_edges (edge_id, group_id, from_camera, to_camera,"
            " min_pass_s, max_pass_s, confidence, source, version, tenant_id, user_id,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?)",
            (edge_id, group_id, from_camera, to_camera, float(min_pass_s),
             None if max_pass_s is None else float(max_pass_s), float(confidence),
             source, tenant_id, user_id, ts, ts),
        )
    return get_topology_edge(db, tenant_id, edge_id, user_id) or {}


def get_topology_edge(db: Database, tenant_id: str, edge_id: str, user_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM region_topology_edges WHERE edge_id = ? AND tenant_id = ? AND user_id = ?",
        (edge_id, tenant_id, user_id),
    )
    return row_to_dict(row) if row else None


def list_topology_edges(db: Database, *, tenant_id: str, user_id: str, group_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM region_topology_edges WHERE group_id = ? AND tenant_id = ?"
        " AND user_id = ? ORDER BY from_camera, to_camera",
        (group_id, tenant_id, user_id),
    )
    return [row_to_dict(r) for r in rows]


def update_topology_edge(db: Database, tenant_id: str, user_id: str, edge_id: str,
                         patch: dict) -> dict | None:
    if not get_topology_edge(db, tenant_id, edge_id, user_id):
        return None
    allowed = ("min_pass_s", "max_pass_s", "confidence", "source")
    fields = {k: patch[k] for k in allowed if k in patch}
    if "min_pass_s" in fields and "max_pass_s" in fields and fields["max_pass_s"] is not None:
        if float(fields["min_pass_s"]) > float(fields["max_pass_s"]):
            raise ValueError("invalid_topology_edge:min_gt_max")
    if fields:
        fields["version"] = int(get_topology_edge(db, tenant_id, edge_id, user_id)["version"]) + 1
        fields["updated_at"] = now_iso()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        with db.tx() as cur:
            cur.execute(
                f"UPDATE region_topology_edges SET {assignments} WHERE edge_id = ?"
                " AND tenant_id = ? AND user_id = ?",
                (*fields.values(), edge_id, tenant_id, user_id),
            )
    return get_topology_edge(db, tenant_id, edge_id, user_id)


def delete_topology_edge(db: Database, tenant_id: str, user_id: str, edge_id: str) -> bool:
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM region_topology_edges WHERE edge_id = ? AND tenant_id = ? AND user_id = ?",
            (edge_id, tenant_id, user_id),
        )
        return cur.rowcount > 0


def create_clock_calibration(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                             camera_id: str = "", offset_s: float | None = None,
                             uncertainty_s: float = 60.0, offset_source: str = "unknown",
                             alignment: str = "unknown", basis_zh: str = "", basis_en: str = "",
                             anchor_from_ms: float | None = None,
                             anchor_to_ms: float | None = None) -> dict:
    # 未知对齐：偏移必须为空，绝不伪造 0（宪法 V / FR-016）。
    if alignment == "unknown":
        offset_s = None
    if alignment == "measured" and offset_s is None:
        raise ValueError("measured_offset_required")
    calibration_id = gen_id("cal_")
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO camera_clock_calibrations (calibration_id, video_id, camera_id,"
            " offset_s, uncertainty_s, offset_source, alignment, basis_zh, basis_en,"
            " anchor_from_ms, anchor_to_ms, version, tenant_id, user_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?)",
            (calibration_id, video_id, camera_id or "", offset_s, float(uncertainty_s),
             offset_source, alignment, basis_zh or "", basis_en or "",
             anchor_from_ms, anchor_to_ms, tenant_id, user_id, ts, ts),
        )
    return get_clock_calibration(db, tenant_id, calibration_id, user_id) or {}


def get_clock_calibration(db: Database, tenant_id: str, calibration_id: str, user_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM camera_clock_calibrations WHERE calibration_id = ?"
        " AND tenant_id = ? AND user_id = ?",
        (calibration_id, tenant_id, user_id),
    )
    return row_to_dict(row) if row else None


def list_clock_calibrations(db: Database, *, tenant_id: str, user_id: str,
                            video_id: str | None = None) -> list[dict]:
    if video_id:
        rows = db.query(
            "SELECT * FROM camera_clock_calibrations WHERE video_id = ? AND tenant_id = ?"
            " AND user_id = ? ORDER BY version DESC",
            (video_id, tenant_id, user_id),
        )
    else:
        rows = db.query(
            "SELECT * FROM camera_clock_calibrations WHERE tenant_id = ? AND user_id = ?"
            " ORDER BY created_at DESC",
            (tenant_id, user_id),
        )
    return [row_to_dict(r) for r in rows]


def latest_clock_calibration(db: Database, *, tenant_id: str, user_id: str, video_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM camera_clock_calibrations WHERE video_id = ? AND tenant_id = ?"
        " AND user_id = ? ORDER BY version DESC LIMIT 1",
        (video_id, tenant_id, user_id),
    )
    return row_to_dict(row) if row else None


def update_clock_calibration(db: Database, tenant_id: str, user_id: str, calibration_id: str,
                             patch: dict) -> dict | None:
    current = get_clock_calibration(db, tenant_id, calibration_id, user_id)
    if not current:
        return None
    allowed = ("offset_s", "uncertainty_s", "offset_source", "alignment",
               "basis_zh", "basis_en", "anchor_from_ms", "anchor_to_ms", "camera_id")
    fields = {k: patch[k] for k in allowed if k in patch}
    alignment = fields.get("alignment", current["alignment"])
    if alignment == "unknown":
        fields["offset_s"] = None
    if alignment == "measured" and fields.get("offset_s", current["offset_s"]) is None:
        raise ValueError("measured_offset_required")
    fields["version"] = int(current["version"]) + 1
    fields["supersedes"] = calibration_id
    fields["updated_at"] = now_iso()
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with db.tx() as cur:
        cur.execute(
            f"UPDATE camera_clock_calibrations SET {assignments} WHERE calibration_id = ?"
            " AND tenant_id = ? AND user_id = ?",
            (*fields.values(), calibration_id, tenant_id, user_id),
        )
    return get_clock_calibration(db, tenant_id, calibration_id, user_id)


def create_fused_event(db: Database, *, tenant_id: str, user_id: str, investigation_id: str,
                       subject_key: str, subject_key_kind: str, event_type: str,
                       camera_ids: list, name_zh: str, name_en: str,
                       group_id: str = "", wall_start: str | None = None, wall_end: str | None = None,
                       alignment: str = "unknown", uncertainty_s: float = 0.0,
                       status: str = "suspected", body_eligible: bool = False,
                       evidence_frames: list | None = None, evidence_measurement: dict | None = None,
                       evidence_quotes: list | None = None, independent_corroboration_count: int = 0,
                       reachability_verdict: str = "unknown",
                       limitations_zh: str = "", limitations_en: str = "") -> dict:
    fused_event_id = gen_id("fevt_")
    ts = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO region_fused_events (fused_event_id, investigation_id, group_id,"
            " subject_key, subject_key_kind, event_type, camera_ids_json, wall_start, wall_end,"
            " alignment, uncertainty_s, status, body_eligible, evidence_frames_json,"
            " evidence_measurement_json, evidence_quotes_json, independent_corroboration_count,"
            " reachability_verdict, name_zh, name_en, limitations_zh, limitations_en,"
            " version, stale, tenant_id, user_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,0,?,?,?,?)",
            (fused_event_id, investigation_id, group_id or "", subject_key, subject_key_kind,
             event_type, json.dumps(camera_ids or [], ensure_ascii=False), wall_start, wall_end,
             alignment, float(uncertainty_s), status, 1 if body_eligible else 0,
             json.dumps(evidence_frames or [], ensure_ascii=False),
             json.dumps(evidence_measurement or {}, ensure_ascii=False),
             json.dumps(evidence_quotes or [], ensure_ascii=False),
             int(independent_corroboration_count), reachability_verdict, name_zh, name_en,
             limitations_zh or "", limitations_en or "", tenant_id, user_id, ts, ts),
        )
    return get_fused_event(db, tenant_id, fused_event_id, user_id) or {}


def get_fused_event(db: Database, tenant_id: str, fused_event_id: str, user_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM region_fused_events WHERE fused_event_id = ? AND tenant_id = ? AND user_id = ?",
        (fused_event_id, tenant_id, user_id),
    )
    return row_to_dict(row) if row else None


def list_fused_events(db: Database, *, tenant_id: str, user_id: str,
                      investigation_id: str | None = None, group_id: str | None = None) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list = [tenant_id, user_id]
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if group_id:
        clauses.append("group_id = ?")
        params.append(group_id)
    rows = db.query(
        f"SELECT * FROM region_fused_events WHERE {' AND '.join(clauses)} ORDER BY created_at",
        tuple(params),
    )
    return [row_to_dict(r) for r in rows]


def mark_fused_events_stale(db: Database, *, tenant_id: str, user_id: str,
                            investigation_id: str | None = None, group_id: str | None = None) -> int:
    clauses = ["tenant_id = ?", "user_id = ?", "stale = 0"]
    params: list = [tenant_id, user_id]
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if group_id:
        clauses.append("group_id = ?")
        params.append(group_id)
    with db.tx() as cur:
        cur.execute(
            f"UPDATE region_fused_events SET stale = 1, version = version + 1, updated_at = ?"
            f" WHERE {' AND '.join(clauses)}",
            (now_iso(), *params),
        )
        return cur.rowcount


def add_event_corroboration(db: Database, *, tenant_id: str, user_id: str, fused_event_id: str,
                            source_video_id: str, source_event_ref: str, track: str,
                            source_camera_id: str = "", independent: bool = True,
                            independence_group_id: str = "", content_hash: str = "",
                            non_independent_reason: str | None = None) -> dict:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO region_event_corroborations (fused_event_id, source_video_id,"
            " source_camera_id, source_event_ref, track, independent, independence_group_id,"
            " content_hash, non_independent_reason, tenant_id, user_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT (fused_event_id, source_video_id, source_event_ref) DO UPDATE SET"
            " independent = excluded.independent, track = excluded.track,"
            " non_independent_reason = excluded.non_independent_reason",
            (fused_event_id, source_video_id, source_camera_id or "", source_event_ref, track,
             1 if independent else 0, independence_group_id or "", content_hash or "",
             non_independent_reason, tenant_id, user_id),
        )
    row = db.one(
        "SELECT * FROM region_event_corroborations WHERE fused_event_id = ?"
        " AND source_video_id = ? AND source_event_ref = ? AND tenant_id = ? AND user_id = ?",
        (fused_event_id, source_video_id, source_event_ref, tenant_id, user_id),
    )
    return row_to_dict(row) if row else {}


def list_event_corroborations(db: Database, *, tenant_id: str, user_id: str,
                              fused_event_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM region_event_corroborations WHERE fused_event_id = ?"
        " AND tenant_id = ? AND user_id = ?",
        (fused_event_id, tenant_id, user_id),
    )
    return [row_to_dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 分片上传会话（062；V38 upload_sessions）
# 状态单一权威在库；分片文件在磁盘卷（var/tmp/chunked/...），GC 按库清扫。
# 所有查询双收窄 tenant_id + user_id；取不到返回 None → 接口层同形 404。
# ---------------------------------------------------------------------------
def create_upload_session(db: Database, *, tenant_id: str, user_id: str, filename: str,
                          total_size: int, chunk_size: int) -> dict:
    upload_id = gen_id("up_")
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO upload_sessions (id, tenant_id, user_id, filename, total_size,"
            " chunk_size, received_chunks, received_bytes, status, video_id,"
            " created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,'[]',0,'uploading','',?,?)",
            (upload_id, tenant_id, user_id, filename, int(total_size), int(chunk_size),
             now, now),
        )
    return get_upload_session(db, tenant_id=tenant_id, user_id=user_id,
                              upload_id=upload_id) or {}


def get_upload_session(db: Database, *, tenant_id: str, user_id: str,
                       upload_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM upload_sessions WHERE id = ? AND tenant_id = ? AND user_id = ?",
        (upload_id, tenant_id, user_id),
    )
    if not row:
        return None
    out = row_to_dict(row)
    out["received_chunks"] = loads(out.get("received_chunks") or "[]", [])
    return out


def list_active_upload_sessions(db: Database, *, tenant_id: str, user_id: str) -> list[dict]:
    rows = db.query(
        "SELECT * FROM upload_sessions WHERE tenant_id = ? AND user_id = ?"
        " AND status = 'uploading' ORDER BY created_at",
        (tenant_id, user_id),
    )
    out = []
    for r in rows:
        d = row_to_dict(r)
        d["received_chunks"] = loads(d.get("received_chunks") or "[]", [])
        out.append(d)
    return out


def mark_upload_chunk(db: Database, *, tenant_id: str, user_id: str, upload_id: str,
                      index: int, size: int) -> dict | None:
    """幂等登记一片：同 index 重传不重复计数；received_bytes 按去重后清单重算。"""
    sess = get_upload_session(db, tenant_id=tenant_id, user_id=user_id, upload_id=upload_id)
    if not sess or sess["status"] != "uploading":
        return None
    received = sorted({*(int(i) for i in sess["received_chunks"]), int(index)})
    # 每片尺寸由协议决定（末片可短）；这里按 index 重算期望总字节，避免覆盖漂移。
    chunk_size = int(sess["chunk_size"])
    total = int(sess["total_size"])
    nbytes = sum(min(chunk_size, total - i * chunk_size) for i in received)
    with db.tx() as cur:
        cur.execute(
            "UPDATE upload_sessions SET received_chunks = ?, received_bytes = ?,"
            " updated_at = ? WHERE id = ? AND tenant_id = ? AND user_id = ?",
            (json.dumps(received), nbytes, now_iso(), upload_id, tenant_id, user_id),
        )
    return get_upload_session(db, tenant_id=tenant_id, user_id=user_id, upload_id=upload_id)


def finish_upload_session(db: Database, *, tenant_id: str, user_id: str, upload_id: str,
                          status: str, video_id: str = "") -> dict | None:
    if status not in ("completed", "aborted", "expired"):
        raise ValueError("终态必须是 completed/aborted/expired")
    with db.tx() as cur:
        cur.execute(
            "UPDATE upload_sessions SET status = ?, video_id = ?, updated_at = ?"
            " WHERE id = ? AND tenant_id = ? AND user_id = ? AND status = 'uploading'",
            (status, video_id, now_iso(), upload_id, tenant_id, user_id),
        )
    return get_upload_session(db, tenant_id=tenant_id, user_id=user_id, upload_id=upload_id)


def list_expired_upload_sessions(db: Database, *, cutoff_iso: str) -> list[dict]:
    """只读：updated_at 早于 cutoff 的 uploading 会话（GC dry-run 用）。"""
    rows = db.query(
        "SELECT * FROM upload_sessions WHERE status = 'uploading' AND updated_at < ?",
        (cutoff_iso,))
    return [row_to_dict(r) for r in rows]


def get_upload_session_by_id(db: Database, upload_id: str) -> dict | None:
    """仅 GC 孤儿清扫用（平台级运维，不按租户收窄；业务路径一律走双收窄版本）。"""
    row = db.one("SELECT * FROM upload_sessions WHERE id = ?", (upload_id,))
    return row_to_dict(row) if row else None


def expire_upload_sessions(db: Database, *, cutoff_iso: str,
                           tenant_id: str = "", user_id: str = "") -> list[dict]:
    """把 updated_at 早于 cutoff 的 uploading 会话置 expired，返回被置的行（含路径信息）。"""
    sql = ("SELECT * FROM upload_sessions WHERE status = 'uploading' AND updated_at < ?")
    args: list = [cutoff_iso]
    if tenant_id and user_id:
        sql += " AND tenant_id = ? AND user_id = ?"
        args += [tenant_id, user_id]
    rows = db.query(sql, tuple(args))
    out = [row_to_dict(r) for r in rows]
    for d in out:
        with db.tx() as cur:
            cur.execute(
                "UPDATE upload_sessions SET status = 'expired', updated_at = ?"
                " WHERE id = ? AND status = 'uploading'",
                (now_iso(), d["id"]),
            )
    return out
