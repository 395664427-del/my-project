"""平台面向用户的文案（错误码 → 中/英）。

为什么单独一份而不是复用引擎的 `panoptes.i18n.strings`：两者的受众不同——
引擎面向命令行与报告，平台面向 HTTP 客户端；混在一起会让任一侧新增文案时被迫理解另一侧。
**但纪律相同**（宪法 Principle IV）：新增任何面向用户的码，必须同批补齐中英两份，
`audit()` 是这条纪律的可执行证明（缺翻数必须为 0，测试里跑）。
"""

from __future__ import annotations

#: 错误码 → {zh, en}。文案要给出"下一步能做什么"，不要只描述失败。
ERRORS: dict[str, dict[str, str]] = {
    # ---- 认证与权限 ----
    "unauthenticated": {"zh": "未认证或会话已过期，请重新登录。", "en": "Not authenticated or the session has expired. Please sign in again."},
    "bad_credentials": {"zh": "账号或密码不正确。", "en": "Incorrect account or password."},
    "forbidden": {"zh": "当前账号无权执行该操作。", "en": "This account is not allowed to perform that action."},
    "user_disabled": {"zh": "账号已被停用，请联系平台管理员。", "en": "This account has been disabled. Please contact the platform administrator."},
    "username_taken": {"zh": "该用户名已被占用，请换一个。", "en": "That username is already taken."},
    "invite_invalid": {"zh": "邀请码无效或已停用。", "en": "The invite code is invalid or disabled."},
    "password_too_short": {"zh": "口令至少 8 位。", "en": "The password must be at least 8 characters."},
    "last_admin_protected": {"zh": "不能停用或降级最后一个平台管理员。", "en": "The last platform administrator cannot be disabled or demoted."},
    # ---- 通用 ----
    "not_found": {"zh": "资源不存在。", "en": "Resource not found."},
    "validation_failed": {"zh": "请求参数不合法：{detail}", "en": "Invalid request: {detail}"},
    "internal_error": {"zh": "服务内部错误，请稍后重试（请求标识 {request_id}）。", "en": "Internal server error, please retry later (request id {request_id})."},
    "unreachable": {"zh": "无法连接数据面。", "en": "The data plane is unreachable."},
    "rate_limited": {"zh": "请求过于频繁，请在 {retry_after} 秒后重试。", "en": "Too many requests. Please retry in {retry_after} seconds."},
    "quota_exceeded": {"zh": "本租户的模型调用额度已用尽，本次提交未产生任何模型调用。请管理员在「系统管理」中调整额度。",
                       "en": "This tenant's model-call quota is exhausted; no model call was made. Ask the administrator to adjust the quota."},
    # ---- 模型配置 ----
    "model_not_configured": {"zh": "尚未配置模型：全流程分析（analyze）需要模型。请到「模型与接入」配置，或改用扫描分析（scan，零 token）。",
                             "en": "No model configured: full analysis (analyze) needs one. Configure it in “Models & Access”, or use scan analysis (zero token)."},
    "model_config_invalid": {"zh": "模型配置不合法：{detail}", "en": "Invalid model configuration: {detail}"},
    "model_auth_failed": {"zh": "模型网关拒绝了凭证（{detail}）。请检查 API Key 是否有效、是否与所选服务商匹配。",
                          "en": "The model gateway rejected the credential ({detail}). Check that the API key is valid and matches the provider."},
    "model_unreachable": {"zh": "无法连接模型网关（{detail}）。请检查 base_url 与网络。",
                          "en": "Cannot reach the model gateway ({detail}). Check the base URL and network."},
    "model_unsupported": {"zh": "该网关不支持 /models 列表接口，请手工填写模型名。",
                          "en": "This gateway has no /models endpoint; enter model names manually."},
    "model_vision_missing": {"zh": "该模型不支持图像输入，本平台的分析依赖多模态能力。",
                             "en": "This model does not accept image input; the platform's analysis requires multimodal capability."},
    "secret_box_error": {"zh": "{detail}", "en": "{detail}"},
    "model_test_failed": {"zh": "连通性测试失败：{detail}", "en": "Connectivity test failed: {detail}"},
    # ---- 上传与视频 ----
    "upload_missing": {"zh": "请选择要上传的视频文件。", "en": "Please choose a video file to upload."},
    "upload_too_large": {"zh": "文件超过上限（{limit_mb} MB）。", "en": "The file exceeds the {limit_mb} MB limit."},
    "video_unreadable": {"zh": "该文件无法解析为视频（容器损坏、零帧或并非视频）：{detail}",
                         "en": "The file cannot be parsed as video (corrupt container, no frames, or not a video): {detail}"},
    "video_deleted": {"zh": "该视频已被删除，无法再提交分析。", "en": "This video has been deleted and can no longer be analysed."},
    # ---- 任务 ----
    "task_not_cancellable": {"zh": "该任务已到达终态（{status}），无法取消。", "en": "This task already reached a final state ({status}); it cannot be cancelled."},
    "task_video_missing": {"zh": "任务引用的视频不可用。", "en": "The video referenced by this task is unavailable."},
    "engine_failed": {"zh": "引擎执行失败：{detail}", "en": "The analysis engine failed: {detail}"},
    "engine_timeout": {"zh": "引擎执行超时（超过 {seconds} 秒），已终止。", "en": "The analysis engine timed out (over {seconds}s) and was terminated."},
    "restart_interrupted": {"zh": "服务重启中断了本次分析：进程已不在，任务如实标记为失败（未完成的产物保留在任务目录中）。",
                            "en": "A service restart interrupted this analysis. The process is gone, so the task is honestly marked failed (partial artifacts remain in the task directory)."},
    "artifact_not_found": {"zh": "该产物不存在（可能未生成，例如只跑了扫描分析）。", "en": "That artifact does not exist (it may not have been produced, e.g. a scan-only task)."},
    "cancel_requested": {"zh": "已请求取消：引擎完成当前阶段后停止。", "en": "Cancellation requested; the engine will stop after the current stage."},
    # ---- 管理 ----
    "settings_invalid": {"zh": "设置项不合法：{detail}", "en": "Invalid setting: {detail}"},
    "tenant_missing": {"zh": "租户不存在。", "en": "Tenant not found."},
    "admin_only": {"zh": "该功能仅平台管理员可用。", "en": "This feature is available to platform administrators only."},
}

#: 非错误类、也需要双语的固定文案（响应里会直接展示）
NOTICES: dict[str, dict[str, str]] = {
    "askey_issued_once": {"zh": "完整密钥仅此一次展示，平台不再保存可逆形式。",
                          "en": "The full key is shown once; the platform keeps no reversible copy."},
    "default_admin_password": {"zh": "平台仍在使用默认管理员口令，请在部署前修改（设置 PANOPTES_ADMIN_PASSWORD 或在前台改密）。",
                               "en": "The platform still uses the default administrator password. Change it before deployment (set PANOPTES_ADMIN_PASSWORD or change it in the UI)."},
    "local_gateway_imported": {"zh": "已从本机 Kimi Code CLI 配置读取网关并加密入库（凭证内容不回显）。",
                               "en": "Imported the gateway from the local Kimi Code CLI config and stored it encrypted (the credential is never echoed)."},
    "model_test_costs": {"zh": "连通性测试会真实发起一次极小调用（有微不足道的费用）。",
                         "en": "The connectivity test makes one real, minimal call (a negligible cost)."},
}


def t_error(code: str, lang: str = "zh", **vars) -> str:
    """取错误文案；未知码退化为码本身（不静默空串——那会让界面显示空白错误）。"""
    table = ERRORS.get(code)
    if not table:
        return code
    text = table.get(lang) or table.get("zh") or code
    try:
        return text.format(**vars) if vars else text
    except (KeyError, IndexError):
        return text


def t_notice(key: str, lang: str = "zh", **vars) -> str:
    table = NOTICES.get(key)
    if not table:
        return key
    text = table.get(lang) or table.get("zh") or key
    try:
        return text.format(**vars) if vars else text
    except (KeyError, IndexError):
        return text


def audit() -> dict:
    """双语完备自检（宪法 Principle IV 的可执行证明，测试里断言 missing 为空）。"""
    missing: list[tuple[str, str]] = []
    for kind, table in (("error", ERRORS), ("notice", NOTICES)):
        for code, langs in table.items():
            for lang in ("zh", "en"):
                if not (langs.get(lang) or "").strip():
                    missing.append((kind, f"{code}.{lang}"))
    return {"total": len(ERRORS) + len(NOTICES), "missing": missing, "ok": not missing}


def negotiate_lang(*, query: str | None, header: str | None, user_lang: str | None,
                   tenant_lang: str | None, default: str = "zh") -> tuple[str, bool]:
    """语言协商（FR-032/035）：`?lang=` > Accept-Language > 用户 > 租户 > 平台默认。

    返回 `(实际所用语言, 是否发生了回落)`——第二项让响应能如实说明"你要的语种我们不支持"。
    """
    supported = ("zh", "en")

    def norm(raw: str | None) -> str:
        if not raw:
            return ""
        low = raw.strip().lower()
        for cand in supported:
            if low == cand or low.startswith(cand + "-") or low.startswith(cand + "_"):
                return cand
        return ""

    asked: list[str] = []
    if query:
        asked.append(query)
        hit = norm(query)
        if hit:
            return hit, False

    if header:
        # `Accept-Language: en-US,en;q=0.9,zh;q=0.8` → 按出现顺序取第一个支持的语种
        tags = [p.split(";")[0].strip() for p in header.split(",") if p.strip()]
        asked.extend(tags)
        for tag in tags:
            hit = norm(tag)
            if hit:
                return hit, False

    for raw in (user_lang, tenant_lang, default):
        hit = norm(raw)
        if hit:
            # 明确请求过但不支持任何一项 → 如实标记"回落了"
            return hit, bool(asked)

    return norm(default) or "zh", bool(asked)
