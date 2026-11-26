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
    "guest_token_invalid": {"zh": "游客令牌无效、已使用、已过期或已被吊销。请向平台管理员索取新的令牌。",
                            "en": "The guest token is invalid, already used, expired, or revoked. Ask the platform administrator for a new one."},
    "guest_token_ttl_invalid": {"zh": "游客令牌有效期必须是 1–168 小时。", "en": "Guest-token lifetime must be between 1 and 168 hours."},
    "password_too_short": {"zh": "口令至少 8 位。", "en": "The password must be at least 8 characters."},
    "password_needs_letter_digit": {"zh": "口令需同时包含字母与数字（与注册页规则一致）。",
                                    "en": "The password must contain both letters and digits (same rule as the sign-up page)."},
    "password_too_common": {"zh": "该口令过于常见，请换一个不易被猜到的组合。",
                            "en": "That password is too common; choose a combination that is not easily guessed."},
    "last_admin_protected": {"zh": "不能停用或降级最后一个平台管理员。", "en": "The last platform administrator cannot be disabled or demoted."},
    # ---- 通用 ----
    "not_found": {"zh": "资源不存在。", "en": "Resource not found."},
    "validation_failed": {"zh": "请求参数不合法：{detail}", "en": "Invalid request: {detail}"},
    "internal_error": {"zh": "服务内部错误，请稍后重试（请求标识 {request_id}）。", "en": "Internal server error, please retry later (request id {request_id})."},
    "unreachable": {"zh": "无法连接数据面。", "en": "The data plane is unreachable."},
    "rate_limited": {"zh": "请求过于频繁，请在 {retry_after} 秒后重试。", "en": "Too many requests. Please retry in {retry_after} seconds."},
    # ---- 运行时翻译（兜底通道；译文是机器翻译，见 /api/translate）----
    "translation_disabled": {
        "zh": "本部署已关闭运行时翻译；原文仍按产物语言显示，可切换报告语言版本查看。",
        "en": "Runtime translation is disabled on this deployment. The original text still shows in its artifact language; switch the report language version instead."},
    "translation_text_limit": {
        "zh": "待翻译文本过长（单次上限 {limit} 字符），调用方需要先分片。",
        "en": "The text is too long for one translation request (limit {limit} characters); split it first."},
    "translation_empty_text": {
        "zh": "待翻译文本为空（或只有空白字符），没有可翻译的内容。",
        "en": "The text to translate is empty (or whitespace-only); there is nothing to translate."},
    "translation_same_language": {
        "zh": "源语言与目标语言相同，无需翻译。",
        "en": "Source and target languages are the same; translation is unnecessary."},
    "translation_unknown_provider": {
        "zh": "未知的翻译提供方；可用值为 gateway / bing / google。",
        "en": "Unknown translation provider; supported values are gateway, bing and google."},
    "translation_unavailable": {
        "zh": "翻译服务不可用（未配置可用的模型档案或匿名端点被禁用）。原文已保留。",
        "en": "Translation is unavailable (no usable model profile, or anonymous endpoints are disabled). The original text is preserved."},
    "translation_timeout": {
        "zh": "翻译超时，已保留原文。可以重试，或改用报告语言版本。",
        "en": "Translation timed out; the original text is preserved. Retry, or use the report language version."},
    "translation_request_failed": {
        "zh": "翻译请求失败，已保留原文。",
        "en": "The translation request failed; the original text is preserved."},
    "translation_http_error": {
        "zh": "翻译服务返回错误状态，已保留原文。",
        "en": "The translation service returned an error status; the original text is preserved."},
    "translation_invalid_response": {
        "zh": "翻译服务返回了无法解析的内容，已保留原文。",
        "en": "The translation service returned unparseable content; the original text is preserved."},
    "quota_exceeded": {"zh": "本租户的模型调用额度已用尽，本次提交未产生任何模型调用。请管理员在「系统管理」中调整额度。",
                       "en": "This tenant's model-call quota is exhausted; no model call was made. Ask the administrator to adjust the quota."},
    # ---- v1 收口：幂等 / 存储 / 媒体 / 租约 / 保留 ----
    "idempotency_conflict": {"zh": "同一个 Idempotency-Key 被用于了不同的请求内容。请换一个 Key，或原样重放原请求。",
                             "en": "The same Idempotency-Key was used for a different request. Use a new key, or replay the original request unchanged."},
    "idempotency_key_invalid": {"zh": "Idempotency-Key 不合法：必须是 1–128 个字符。",
                                "en": "Invalid Idempotency-Key: it must be 1–128 characters."},
    "storage_unavailable": {"zh": "对象存储暂不可用，请稍后重试。已产生的分析任务不受影响。",
                            "en": "Object storage is unavailable; please retry later. Running analyses are not affected."},
    "storage_object_missing": {"zh": "该产物在对象存储中不存在（记录还在，但对象已丢失）。这不是「未检出」——请从备份恢复或重新分析。",
                               "en": "The artifact is missing from object storage (the record exists but the object is gone). This is not “nothing detected”; restore from backup or re-run the analysis."},
    "media_token_invalid": {"zh": "媒体链接无效、已过期，或不属于当前任务。请重新获取链接。",
                            "en": "The media link is invalid, expired, or does not belong to this task. Request a new link."},
    "lease_expired": {"zh": "任务租约过期且已超过重试上限：执行器已不在，任务如实标记为失败。未完成的产物可能保留。",
                      "en": "The task lease expired and the retry limit was reached: the worker is gone, so the task is honestly marked failed. Partial artifacts may remain."},
    "retention_expired": {"zh": "该任务或产物已超过保留期并被清理。",
                          "en": "This task or artifact passed its retention period and was cleaned up."},
    "worker_unavailable": {"zh": "当前没有可用的执行器（worker）心跳，任务会排队等待。",
                           "en": "No worker heartbeat is currently available; tasks will queue until one returns."},
    "db_unavailable": {"zh": "关系库暂不可用，请稍后重试。", "en": "The relational database is unavailable; please retry later."},
    # ---- 模型配置 ----
    "model_not_configured": {"zh": "尚未配置模型：全流程分析（analyze）需要模型。请到「模型与接入」配置，或改用扫描分析（scan，零 token）。",
                             "en": "No model configured: full analysis (analyze) needs one. Configure it in “Models & Access”, or use scan analysis (zero token)."},
    "model_config_invalid": {"zh": "模型配置不合法：{detail}", "en": "Invalid model configuration: {detail}"},
    "model_auth_failed": {"zh": "模型网关拒绝了凭证（{detail}）。请检查 API Key 是否有效、是否与所选服务商匹配。",
                          "en": "The model gateway rejected the credential ({detail}). Check that the API key is valid and matches the provider."},
    "model_unreachable": {"zh": "无法连接模型网关（{detail}）。请检查 base_url 与网络。",
                          "en": "Cannot reach the model gateway ({detail}). Check the base URL and network."},
    "model_url_blocked": {"zh": "该模型端点指向本机/私网/链路本地地址，或使用了非 HTTPS 地址；平台已按 SSRF 安全策略拒绝。",
                          "en": "The model endpoint points to a local/private/link-local address or uses non-HTTPS; the platform rejected it under its SSRF policy."},
    "model_unsupported": {"zh": "该网关不支持 /models 列表接口，请手工填写模型名。",
                          "en": "This gateway has no /models endpoint; enter model names manually."},
    "model_vision_missing": {"zh": "该模型不支持图像输入，本平台的分析依赖多模态能力。",
                             "en": "This model does not accept image input; the platform's analysis requires multimodal capability."},
    "secret_box_error": {"zh": "{detail}", "en": "{detail}"},
    "model_test_failed": {"zh": "连通性测试失败：{detail}", "en": "Connectivity test failed: {detail}"},
    "capability_gap": {"zh": "当前能力覆盖不了这个场景：这是能力缺口，不是执行失败。请按提示改用可用的场景包或先补能力。",
                        "en": "The current capability does not cover this scene. This is a capability gap, not an execution failure; follow the hint to use a supported pack or fill the gap first."},
    "model_not_verified": {"zh": "这份模型档案还没有通过多模态测试（或测试后配置又改过）。请先在「模型与接入」里测试通过，再提交全流程分析；扫描分析（scan）不受影响。",
                            "en": "This model profile has not passed the multimodal test (or its config changed after testing). Test it in “Models & Access” before submitting a full analysis; scan analysis still works."},
    "model_profile_limit": {"zh": "每个账号最多保存 {limit} 份模型档案，请先删除不用的档案。",
                             "en": "Each account can keep at most {limit} model profiles; delete an unused one first."},
    # ---- 检索（004）----
    "search_unavailable": {"zh": "检索暂不可用：{detail}。这不是「未命中」——请稍后重试或联系管理员。",
                           "en": "Search is unavailable: {detail}. This is not “no match”; retry later or contact the administrator."},
    "unsupported_modality": {"zh": "当前部署未加载该检索模态：{detail}。请改用文本检索。",
                             "en": "This deployment has not loaded that retrieval modality: {detail}. Use text search instead."},
    "tenant_in_body": {"zh": "租户/用户身份只能来自登录态，不能在请求正文中指定。",
                       "en": "Tenant/user identity comes from authentication only; it must not be sent in the request body."},
    "invalid_filter": {"zh": "检索过滤条件不合法：{detail}。",
                       "en": "Invalid search filter: {detail}."},
    "invalid_cursor": {"zh": "分页游标无效或与本次查询不匹配，请从第一页重新检索。",
                       "en": "The cursor is invalid or does not match this query; start again from the first page."},
    "unprocessable_media": {"zh": "查询媒体无法解析或没有有效帧：{detail}。",
                            "en": "The query media cannot be decoded or has no valid frames: {detail}."},
    "retrieval_artifacts_missing": {"zh": "任务产物不在本机，暂时无法建立索引：{detail}。这不是「无事件」。",
                                    "en": "Task artifacts are not local, so indexing cannot run yet: {detail}. This is not “no events”."},
    "retrieval_media_missing": {"zh": "视频文件不在本节点，无法抽帧建立索引：{detail}。",
                                "en": "The video file is not available on this node, so frames cannot be indexed: {detail}."},
    "retrieval_embed_failed": {"zh": "视觉编码失败，索引未完成：{detail}。这不是「没有内容」。",
                               "en": "Visual encoding failed; indexing did not complete: {detail}. This is not “no content”."},
    # ---- 上传与视频 ----
    "upload_missing": {"zh": "请选择要上传的视频文件。", "en": "Please choose a video file to upload."},
    "upload_too_large": {"zh": "文件超过上限（{limit_mb} MB）。", "en": "The file exceeds the {limit_mb} MB limit."},
    # 062：分片上传（contracts/chunked-upload.md）
    "too_many_uploads": {"zh": "进行中的分片上传已达上限（{limit} 个）。请先完成或放弃旧的上传，再发起新的。",
                         "en": "You have reached the limit of {limit} active chunked uploads. Finish or abort an existing one before starting another."},
    "chunk_size_mismatch": {"zh": "分片尺寸与协议不符（期望 {expected} 字节，实际 {actual} 字节）。请从缺失/损坏的分片续传。",
                            "en": "Chunk size does not match the protocol (expected {expected} bytes, got {actual}). Resume from the missing or corrupt chunk."},
    "chunks_missing": {"zh": "还缺 {count} 个分片（如 index {missing}），无法装配。请续传缺失分片后重试。",
                       "en": "{count} chunk(s) still missing (e.g. index {missing}); cannot assemble. Upload the missing chunks and retry."},
    "upload_session_expired": {"zh": "该上传会话已超过 {ttl_h} 小时有效期，分片已清理。请重新发起上传。",
                               "en": "This upload session expired after {ttl_h} hours and its chunks were cleaned up. Please start a new upload."},
    "video_unreadable": {"zh": "该文件无法解析为视频（容器损坏、零帧或并非视频）：{detail}",
                         "en": "The file cannot be parsed as video (corrupt container, no frames, or not a video): {detail}"},
    "unsupported_image": {"zh": "不支持的影像格式；可用格式：{allowed}",
                          "en": "Unsupported image format; accepted formats: {allowed}"},
    "image_unreadable": {"zh": "该文件无法解析为影像（格式损坏、超过像素上限或并非栅格）：{detail}",
                         "en": "The file cannot be parsed as an image (corrupt, above the pixel limit, or not a raster): {detail}"},
    "media_kind_mismatch": {"zh": "媒体类型不匹配：影像只能提交并行分析（mode=superpod）。",
                            "en": "Media kind mismatch: an image can only be submitted as a parallel analysis (mode=superpod)."},
    "video_deleted": {"zh": "该视频已被删除，无法再提交分析。", "en": "This video has been deleted and can no longer be analysed."},
    # ---- 任务 ----
    "task_not_cancellable": {"zh": "该任务已到达终态（{task_status}），无法取消。", "en": "This task already reached a final state ({task_status}); it cannot be cancelled."},
    "task_active": {"zh": "任务正在执行（{task_status}），不能直接删除。请先取消，等它到达终态后再删除。",
                    "en": "This task is still active ({task_status}) and cannot be deleted. Cancel it first, then delete it once it reaches a final state."},
    "task_video_missing": {"zh": "任务引用的视频不可用。", "en": "The video referenced by this task is unavailable."},
    "task_media_missing": {"zh": "任务引用的媒体（视频或影像）不可用。",
                           "en": "The media (video or image) referenced by this task is unavailable."},
    "engine_failed": {"zh": "引擎执行失败：{detail}", "en": "The analysis engine failed: {detail}"},
    "engine_timeout": {"zh": "引擎执行超时（超过 {seconds} 秒），已终止。", "en": "The analysis engine timed out (over {seconds}s) and was terminated."},
    "restart_interrupted": {"zh": "服务重启中断了本次分析：进程已不在，任务如实标记为失败（未完成的产物保留在任务目录中）。",
                            "en": "A service restart interrupted this analysis. The process is gone, so the task is honestly marked failed (partial artifacts remain in the task directory)."},
    "artifact_not_found": {"zh": "该产物不存在（可能未生成，例如只跑了扫描分析）。", "en": "That artifact does not exist (it may not have been produced, e.g. a scan-only task)."},
    "cancel_requested": {"zh": "已请求取消：引擎完成当前阶段后停止。", "en": "Cancellation requested; the engine will stop after the current stage."},
    # ---- 011 Agent 核心 / 证据 / 计划 ----
    "unsupported": {"zh": "这个请求超出平台当前能力范围：{detail}",
                    "en": "This request is outside the platform's current capabilities: {detail}"},
    "clarification_required": {"zh": "还需要补充关键信息才能继续：{detail}",
                                "en": "More information is required before continuing: {detail}"},
    "invalid_input": {"zh": "参数或格式不合法：{detail}", "en": "Invalid input: {detail}"},
    "permission_denied": {"zh": "当前角色或确认状态不足以执行该操作。",
                          "en": "The current role or confirmation state is insufficient."},
    "confirmation_required": {"zh": "该操作需要用户确认后才能执行。",
                              "en": "This action requires user confirmation."},
    "confirmation_expired": {"zh": "确认已过期或计划已变更，请重新查看计划并确认。",
                             "en": "The confirmation expired or the plan changed; review and confirm again."},
    "capability_unavailable": {"zh": "所需能力当前不可用（{detail}）；可用性和替代路径见能力清单。",
                               "en": "The required capability is unavailable ({detail}); see the capability list for alternatives."},
    "vision_unavailable": {"zh": "当前模型档案不支持图像输入，无法观察画面；这不等于“画面里没有”。",
                           "en": "The selected model profile does not accept images, so frames were not observed; this does not mean nothing was there."},
    "index_unavailable": {"zh": "检索/索引服务不可用；这不等于“没有结果”。",
                          "en": "Retrieval/indexing is unavailable; this is not the same as no results."},
    "timeout": {"zh": "操作超时（{detail}）；已尝试的路径与未完成部分会写入运行记录。",
                "en": "The operation timed out ({detail}); attempted paths and unfinished parts are recorded."},
    "budget_exceeded": {"zh": "调用/token/成本/并发预算已用尽；已停止或降级，并保留了已完成部分。",
                        "en": "The call/token/cost/concurrency budget is exhausted; the run stopped or degraded and kept finished parts."},
    "degraded": {"zh": "结果已降级完成；影响范围见降级记录。",
                 "en": "The result was produced in degraded mode; see the degradation record."},
    "model_error": {"zh": "模型网关错误或返回无效响应；未伪造结果。",
                    "en": "The model gateway failed or returned an invalid response; no result was fabricated."},
    "parse_error": {"zh": "结构化输出解析失败；已按声明重试/降级，不能当作“无事件”。",
                    "en": "Structured output could not be parsed; retry/degradation was applied, and this is not 'no event'."},
    "output_truncated": {"zh": "模型输出在 token 上限处被截断；结论不完整。",
                         "en": "Model output was truncated at the token limit; the result is incomplete."},
    "evidence_insufficient": {"zh": "证据不足：{detail}；结论只能保持疑似/未验证。",
                              "en": "Evidence is insufficient: {detail}; the claim remains suspected/unverified."},
    "citation_unresolved": {"zh": "引用断链或超出当前账号权限，已阻止发布：{detail}",
                            "en": "A citation is broken or unauthorized; publication was blocked: {detail}"},
    "action_failed": {"zh": "外部动作失败：{detail}；副作用状态已记录。",
                      "en": "The external action failed: {detail}; side-effect state was recorded."},
    "internal": {"zh": "内部错误；请用 request_id 反馈，日志中不含凭证。",
                 "en": "Internal error; report it with the request_id. Logs contain no credentials."},
    # ---- 管理 ----
    "settings_invalid": {"zh": "设置项不合法：{detail}", "en": "Invalid setting: {detail}"},
    "tenant_missing": {"zh": "租户不存在。", "en": "Tenant not found."},
    "admin_only": {"zh": "该功能仅平台管理员可用。", "en": "This feature is available to platform administrators only."},
    # ---- 056 华为云就绪：配额 / 注册限流 / 邀请 / 探测依赖 / 白名单 ----
    "storage_quota_exceeded": {"zh": "您的存储空间配额已用尽，本次上传被拒绝。请清理不用的视频，或联系管理员上调配额。",
                               "en": "Your storage quota is exhausted; this upload was rejected. Delete unused videos or ask the administrator to raise the quota."},
    "probe_dependency_missing": {"zh": "服务器缺少媒体探测依赖（ffprobe/ffmpeg），暂时无法受理上传。这不是文件的问题——请联系管理员安装后重试。",
                                 "en": "The server is missing media-probe dependencies (ffprobe/ffmpeg) and cannot accept uploads right now. This is not a problem with your file; ask the administrator to install them and retry."},
    "register_rate_limited": {"zh": "注册尝试过于频繁，请在 {retry_after} 秒后重试。",
                              "en": "Too many registration attempts. Please retry in {retry_after} seconds."},
    "register_locked": {"zh": "注册暂时被锁定，请稍后重试或联系管理员。",
                        "en": "Registration is temporarily locked. Please retry later or contact the administrator."},
    "invalid_allowed_hosts": {"zh": "模型地址白名单不合法：{detail}。每项须为小写主机名（不含协议、路径、端口或通配符）。",
                              "en": "Invalid model-URL allowlist: {detail}. Each entry must be a lowercase hostname (no scheme, path, port, or wildcard)."},
    "video_reason_undecodable": {"zh": "文件损坏或编码无法解码", "en": "the file is corrupt or its codec cannot be decoded"},
    "video_reason_no_video_stream": {"zh": "文件中没有视频流", "en": "the file contains no video stream"},
    "video_reason_probe_timeout": {"zh": "媒体探测超时", "en": "media probing timed out"},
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
    "guest_token_issued_once": {"zh": "完整游客令牌仅此一次展示；请把登录链接发给访客。令牌只能成功使用一次。",
                                 "en": "The full guest token is shown once; send the sign-in link to the guest. It can be used successfully only once."},
    "model_profile_tested": {"zh": "测试通过：快/强模型均接受图像输入。该结论只证明端点可用，不评估真实素材上的判定质量。",
                              "en": "Test passed: both fast and strong models accept image input. This only proves endpoint capability, not judgement quality on real footage."},
    "model_profile_unverified": {"zh": "档案已保存，但尚未通过多模态测试；在测试通过前不能用于全流程分析。",
                                  "en": "Profile saved but not yet verified by the multimodal test; it cannot be used for full analysis until it passes."},
    # ---- 056 华为云就绪 ----
    "password_changed": {"zh": "口令已更新。", "en": "Your password has been updated."},
    "other_devices_signed_out": {"zh": "为安全起见，其他设备上的登录已全部退出，需重新登录。",
                                 "en": "For security, sessions on all other devices have been signed out and must sign in again."},
    "allowlist_empty_warning": {"zh": "白名单为空 = 允许任意公网模型地址。这放宽了 SSRF 防护，请仅在可信部署中留空；生产建议填写具体主机名。",
                                "en": "An empty allowlist permits any public model URL. This relaxes SSRF protection; leave it empty only in trusted deployments, and set explicit hostnames in production."},
    "invite_issued_once": {"zh": "完整邀请令牌仅此一次展示，平台只保存其哈希。请把令牌发给受邀人；它只能成功兑换一次。",
                           "en": "The full invite token is shown once; the platform keeps only its hash. Send it to the invitee; it can be redeemed successfully only once."},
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
    """语言协商（FR-032/035/048）：`?lang=` > 用户设置 > 租户默认 > Accept-Language > 平台默认。

    为什么用户/租户排在浏览器头之前：FR-048 写明的顺序是"个人设置 → 租户默认 →
    浏览器语言"。浏览器语言是**最后的回落**，不是最高优先级——否则中文部署里
    英文系统的浏览器第一次进来就会看到英文界面（实测踩到）。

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

    for raw in (user_lang, tenant_lang):
        hit = norm(raw)
        if hit:
            return hit, bool(asked)

    if header:
        # `Accept-Language: en-US,en;q=0.9,zh;q=0.8` → 按出现顺序取第一个支持的语种
        tags = [p.split(";")[0].strip() for p in header.split(",") if p.strip()]
        asked.extend(tags)
        for tag in tags:
            hit = norm(tag)
            if hit:
                return hit, bool(asked)

    return norm(default) or "zh", bool(asked)
