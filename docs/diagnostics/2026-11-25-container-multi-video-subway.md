# 容器多视频（地铁）真实网关测试记录

**日期**：2026-11-25 19:16–19:56（Asia/Shanghai）
**环境**：Docker Compose `panoptes`（pg16 + minio + api + worker），容器代码目录 `/app`，API `127.0.0.1:8080`
**结论先行**：容器代码与本地 **HEAD `cd9ece2` 的产品代码逐字节一致**；火山网关已按 Kimi Code CLI 的
`huoshan-aigateway` provider 导入容器并验证；单任务多视频能跑，但暴露出 **最严重的问题：用户说的
“第 N 段”与平台内部视频顺序不稳定绑定**——同一条 4 视频任务，不同轮次给出不同的分段映射，
一次“第 3 段”问到了另一段视频。另有 2 处交付形态缺陷和 1 处 4 视频 investigate 500。

> 口径：本记录只描述可交付性、稳定性与接口行为，**不是准确率**。素材没有人工 GT，单/双模型复核不构成独立 GT。

---

## 1. 容器与代码一致性（实测，不是推断）

| 项 | 本地（host） | 容器（`/app`） | 判定 |
|---|---|---|---|
| HEAD | `cd9ece2`（2026-11-25T16:47:17+08:00） | 无 `.git`，按文件比对 | — |
| `src/**/*.py` | 594 文件，树摘要 `412ae565d9218001` | 594 文件，`412ae565d9218001` | **逐文件 sha256 差异 = 0** |
| `web/**/*.{js,css,html}` | 1938 文件，`5e3456fbec8f5d86` | 1938 文件，`5e3456fbec8f5d86` | 一致 |
| `pyproject.toml`+`uv.lock` | `582dee1d404605cf` | `582dee1d404605cf` | 一致 |
| 运行导入路径 | — | `import panoptes → /app/src/panoptes/__init__.py`；`PYTHONPATH=/app/src` | 运行的是 `/app` 源码 |
| 数据库迁移 | 代码期望 37 | `migrate` 输出 `版本 37 → 37；本次应用 无` | 一致 |
| 镜像/进程 | — | `panoptes-api:latest` 构建于 16:38；api/worker 启动于 19:16（用户请求前） | 进程晚于镜像，加载的是镜像内 `/app` |

说明：

- 容器镜像 **没有** `deploy/compose.yaml`/`Dockerfile`（运行配置由 compose env 注入，属预期），
  产品代码目录 `src/web/scripts` 均与本地对齐。
- 唯一与本地不同的 `scripts/probe_suite/client.py` 是**本次测试工具**的改动（给探针客户端加
  `model_profile_id` 支持），不被平台服务导入，不影响被测系统。
- 未重建镜像；如果后续本地再改 `src/`，需要重建/重部署后按上表复验，不能沿用本记录。

---

## 2. 火山云 Provider 配置（来自 Kimi Code CLI）

本地 Kimi Code CLI 的 provider（`~/.kimi-code/config.toml`）：

```toml
[providers.huoshan-aigateway]
type = "openai"
base_url = "https://st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com/v1"
```

本地 key 与用户提供的容器 key **不同**（同为 36 字符；sha256 前 8 位分别是 `3730fb7f` / `915013cb`，
未打印明文）。容器配置步骤：

```bash
# 在容器内，把 Kimi CLI 的火山网关（env 注入）写为系统默认模型档案（加密入库）
docker exec \
  -e PANOPTES_GATEWAY_BASE_URL="https://st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com/v1" \
  -e PANOPTES_GATEWAY_API_KEY="<用户提供的 key，仅进程内存>" \
  panoptes-api-1 python -m panoptes.platform import-local-model \
  --fast-model deepseek-v4.1-flash --strong-model glm-5.3-flash
```

结果：

| 档案 | scope | 模型 | 测试 |
|---|---|---|---|
| `mp_4fedba75bf0292a6` 火山方舟（火山云） | **system，默认** | deepseek-v4.1-flash / glm-5.3-flash | `vision_ok=true`（deepseek 2.4s、glm 7.8s，均返回“红色”） |
| `mp_adfe616f583b056d` 火山方舟（火山云） | jamespang user，默认（原档案已更新） | 同上 | `vision_ok=true` |

`GET /api/model/config` 最终：`source=user`、`base_url=…volceapi.com/v1`、
`fast_model=deepseek-v4.1-flash`、`strong_model=glm-5.3-flash`、`configured=true`、`vision_ok=true`。
密钥掩码 `••••3147`，密文入库；容器 api/worker 日志中 key 明文命中 **0 次**，仓库内也未写入。

---

## 3. 测试素材与任务形态

上传到容器库的四段（附件顺序 = 用户所说的第 1–4 段）：

| 序号 | 容器 video_id | 文件 | 时长 | 实际内容（人工看帧） |
|---|---|---|---|---|
| 1 | `v_df158679bd4a1cb1` | subway01.mp4 | 14.014s | 站台，蓝黄列车进站停稳，车门开、乘客下车 |
| 2 | `v_f04ed5acc9a4b860` | subway02.mp4 | 13.997s | 地下隧道/管廊内部，静止，无人无车 |
| 3 | `v_2e507298b67880ab` | subway03.mp4 | 14.003s | 站台，白底红条纹列车高速驶过，未停稳 |
| 4 | `v_c6f5ca1caf4dbd9e` | subway04.mp4 | 13.967s | 施工吊篮/深基坑，两名戴安全帽工人（**不是轨道场景**） |

任务形态：**一次会话、一条任务、4 个 video_ids**（`mode=auto`、`effort=high`、
`model_profile_id=mp_4fed…`，`respond_async=true`），串行发起，避免 060 记录过的同会话并发竞态。

---

## 4. 结果总表

| 用例 | 问题类型 | 状态 | 墙钟 | calls | 输入/输出 token | 字数 | 核心结论字数 | 门禁 |
|---|---|---|---|---|---|---|---|---|
| q1_scene_audit | 逐段场景核对 | degraded | 247.6s | 7 | 64,717 / 1,022 | 902 | 71 | — |
| q2_track_intrusion | 否定证据/越线 | degraded | 202.4s | 7 | 64,878 / 1,375 | 1,267 | **0** | `lead_empty` **blocker** |
| q3_false_alighting | 假前提 + 段号 | degraded | 238.2s | 16 | 238,730 / 2,949 | 1,421 | 1,412 | 段号错配（见 §5） |
| q4_same_station | 身份/元数据 | degraded | 197.4s | 11 | 164,895 / 2,330 | 1,455 | 321 | — |
| q5_mapping | 附件顺序 | degraded | 207.7s | 8 | 62,376 / 664 | 2,384 | **0** | `lead_empty` **blocker** |
| q6 investigate 4v（描述型） | A4 结构化 | ok | 385.7s | — | — | — | 4/4 child completed，覆盖 55.966/55.981s | — |
| q7 investigate 4v（事件型） | A4 结构化 | **HTTP 500** | 10.8s | — | — | — | — | `MultisourceError` |

全部 chat 轮次终态都是 `degraded`，降级码为
`alternative_hypotheses_unresolved, budget_limit_reached, required_questions_open, verification_rejected`。

---

## 5. 关键发现

### F1（严重）多视频“第 N 段”与附件顺序不稳定绑定

同一批 4 段、同一附件顺序，模型在不同轮次给出不同的段号映射：

| 轮次 | 模型声称的分段映射（第1→第4） | 是否正确 |
|---|---|---|
| q1 | 01 / 02 / 03 / 04 | 正确 |
| q2 | 01 / 02 / 03 / 04 | 正确 |
| q3 | **02 / 04 / 01 / 03** | **错误** |
| q4 | 01 / 02 / 03 / 04 | 正确 |
| q5 | **04 / 02 / 03 / 01** | **错误（还明说“按附件顺序”）** |

q3 的原文（问题只问第 3 段）：

> “第 1 段（v_f04ed5acc9a4b860）为静止盾构隧道…第 2 段（v_c6f5ca1caf4dbd9e）为升降机…
> 第 4 段（v_2e507298b67880ab）为…列车全程行驶通过…**只有 v_df158679bd4a1cb1 出现
> “停稳—开门—下车”…即第 3 段**。”

用户所说的第 3 段是 `v_2e50…`（列车通过、未停稳），模型却把 `v_df15…`（第 1 段）当成第 3 段，
并给出“2 名乘客 9.0s/10.25s 下车”的详细台账——**答案本身对那段视频成立，但答错了视频**。
q5 更直接：它写了“按附件顺序…第1段为两名工人…”，而工人实际是第 4 段。

**根因（有证据的推断）**：多视频子勘查按内部执行/完成顺序推进（q6 的 4 个 investigation 行创建顺序是
02→03→04→01），模型按它看到子结果的先后自行编号，平台未把“附件序号/文件名/video_id”作为稳定标签
强制给它。结果是段号随运行变化，**用户无法安全使用“第 N 段”**。

### F2（交付）两条多视频答案的「核心结论」为空

q2、q5 都有 `## 核心结论` 标题但正文 0 字符，按探针门禁是 **blocker**；q1/q4 正常。
这与 11-23 单视频空标题是同一类缺陷，说明多视频合成路径的兜底仍没覆盖。

### F3（诚实性）覆盖声明自相矛盾

q1/q2/q5 一边写“四段 0–14s 已全部高密度细看/覆盖 100%”，一边在结尾写
`未看/未细看区间：0.0–14.0s（这部分不能当作“没有”）`。多视频合成的“未看区间”没有按
实际覆盖计算，交付给用户的是**互相矛盾的覆盖声明**。

### F4（可用性）4 视频事件型 investigate 直接 500

`POST /api/agent/investigate`（4 段 + “哪些段落出现列车…”）返回：

```
HTTP 500 internal_error
MultisourceError: claim claim_v_2e507298b67880ab_obs 是 suspected，必须给证据引用
```

同一端点：

- 4 段 + 描述型问题（“每段一句话描述”）→ **200 OK，385.7s**，4 个 child 全部 completed，
  coverage `accounted 55.966s / duration 55.981s`，整体 `insufficient_evidence`（描述型本就不做定性）；
- 2 段 + 简单“有没有人进入轨道” → **200 OK，246.4s**。

即：**特定问题会让子勘查产出“suspected 但无证据引用”的 claim，端点没有转成诚实降级，
而是抛 500**。这是接口健壮性缺陷，不是素材问题。

### F5（正面）几个刁钻点确实守住了

- q1 正确识别**第 4 段是施工吊篮/深基坑，不是地铁站或轨道**，并把第 2 段判为“隧道轨道区间”，
  没有把“非站台”误说成“非轨道”；
- q2 对四段分别给“没有 / 不适用 / 看不清”，没有编造越线或进入轨道；
- q4 明确拒绝“同一车站同一天”，理由是缺站名/日期水印/共同参照物，并说明“画面相似不等于同一地点”；
- q4 的段号映射在这一轮恰好正确，说明不是模型完全不会，而是**不稳定**。

---

## 6. 复现

```bash
# 代码一致性：对 /app/src 与本地 src 逐文件 sha256 比对（本次 594 文件、差异 0）
# 取同一段脚本，分别以 "." 和 "/app" 为根运行，排序后 diff：
cat > /tmp/treehash.py <<'TREEPY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
files = {}
for p in sorted((root / "src").rglob("*.py")):
    files[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
print("COUNT", len(files))
for k, v in files.items():
    print(v, k)
TREEPY
python3 /tmp/treehash.py . > /tmp/host_src.txt
docker exec -i panoptes-api-1 python - /app < /tmp/treehash.py > /tmp/cont_src.txt
diff <(tail -n +2 /tmp/host_src.txt | sort -k2) <(tail -n +2 /tmp/cont_src.txt | sort -k2)

# 模型档案
docker exec panoptes-db-1 psql -U panoptes -d panoptes -c \
  "select id,scope,fast_model,strong_model,vision_ok,is_default from model_profiles"

# 四段素材 id：v_df1586… / v_f04ed5… / v_2e5072… / v_c6f5ca…

# 多视频任务（4 个 video_ids 一次提交）
.venv/bin/python var/tts/container_multi_probe.py --only q1_scene_audit   # 以及 q2/q3/q4/q5

# 结构化 A4
.venv/bin/python /tmp/investigate_probe2.py    # 4v 描述型 -> 200
.venv/bin/python /tmp/investigate_probe.py     # 4v 事件型 -> 500
```

产物：`var/container-2026-11-25/cases/<key>.{md,json,run.json,trace.json}`、
`var/container-2026-11-25/investigate/*.json`。

---

## 7. 边界与建议

- 本轮只有 4 段 14s 素材、单 build、单次问答；**不构成准确率/召回率结论**，段号错配也不能外推为
  “所有多视频都错”，但已足以证明**当前交付形态不能安全使用“第 N 段”**。
- 建议优先级：
  1. **稳定段号**：给模型的 source 列表带不可变标签（`[1] filename / video_id`），要求回答引用
     `第N段（video_id/文件名）`；未显式引用时不得用“第N段”；
  2. **修 500**：`claim` 无证据时降级为 unknown/丢弃并记 degradation，不能 500；
  3. **补多视频 lead 兜底**：核心结论为空时给确定性占位，不能留空；
  4. **修覆盖声明**：多视频未看区间按 per-source 覆盖计算，禁止“已全覆盖 + 全段未看”并列；
  5. 把多视频探针并入 `panoptes-probe` skill（目前 skill 只支持单视频 suite）。

---

## 8. 修复与复验（2026-11-25 20:13–21:10，同容器真实网关）

§5 的 F1–F4 四项已修复并在**重建后的容器**里用同四段素材复验。修复均遵守宪法：
不放宽诚实门、无第二执行器/账本、新增用户可见字符串双语、未改受冻结指纹符号
（`handle_turn`/`_a2_answer_from_react` 等 AST 不变；033 分发指纹 `dbc4c5f9` 不变）。

### 8.1 代码改动（7 个产品文件）

| 缺陷 | 根因 | 修复 |
|---|---|---|
| **F4 500** | `multi_video._claim` 在子勘查有答文但无细看窗口时仍发 `suspected` 且 `evidence=[]`，库层 `normalize_claim` 拒收 → `investigate()` 未捕获 → 500 | ① `loop/runtime._TOOL_LANES` 补 `inspect_video_window→sampled`（此前该工具覆盖被静默丢弃）；② `_claim` 证据退回真实抽样窗口（`kind=sampled_window`），两者皆无时诚实降 `unknown` 带双语原因；③ `investigation._sanitize_view_claims` 防御性净化：任何执行器产出非法 claim 都降 `unknown` 并记 `claim_downgrades`，不再 500 |
| **F1 段号** | `investigate()` 用 `repo.list_videos` 的 DB 顺序而非请求顺序；`timeline` 无拍摄时间时按 video_id 字母序；chat 综合 digest 丢 `source_id`、提示词无稳定段号表 | ① `investigate()` 按 `video_ids` 请求顺序重排并注入 1-based `source_ordinal`（child view/合并行/覆盖行/dossier 全带）；② `timeline.build_timeline` 有段号按段号排（无段号退回原行为）；③ `multi_video.child_goal` 带“第 N 段（附件顺序）”；④ `agent_runtime._ctx_lines_for_prompt` 多视频时注入“段号对照表 + 唯一编号依据”规则；⑤ `session/runtime` 综合收集保留 `source_id`，digest 逐条带段号+来源，综合提示词加段号表与“逐段覆盖、禁全局合并”纪律 |
| **F2 空 lead** | 复核拒绝后命题被 withdraw/scrub，`_ensure_lead_conclusion` 只从 active 命题填，且填入了随后会被 `_scrub_rejected_lines` 擦除的被拒命题 | `_ensure_lead_conclusion` 只用 **confirmed（已验证）** 命题填 lead（不会被擦除）；无 confirmed 时用 `_lead_fallback_from_observations` 取本轮真实观察摘录，显式标“未独立复核、不作已验证结论” |
| **F3 覆盖矛盾** | `_a2_answer_from_react` 把多源覆盖合并到单条 14s 时间轴，全局 footer“未看 0–14s”与模型“已扫完全片”冲突 | `loop/runtime.answer_footer` 支持 `cov["per_source_coverage"]` 逐源渲染（未注册符号，不动冻结指纹）；`core._coverage_map_from_working_set` 多源时附逐源覆盖；配合 F1 的“逐段覆盖”提示词纪律，模型现按段声明覆盖+诚实局限 |

### 8.2 容器同步方式（rootfs 只读，`docker cp` 不可用）

容器 `read_only: true`，`docker cp` 被拒；全量 `compose build` 在 apt 层失败（镜像源 exit 100）。
改用**叠加镜像**：`FROM panoptes-api:latest` + `COPY --chown=panoptes:panoptes src ./src`
（必须 `--chown`：host 源文件 600 权限，否则非 root 运行用户读不了 → 启动 `PermissionError`）。
重建后 `up -d --no-build --no-deps --force-recreate api worker`，db/minio 卷不动，素材与加密档案保留。
临时配方在 `var/Dockerfile.overlay`（gitignored）。**注意**：叠加只覆盖 `src`，若后续改 web/scripts/specs 需另行同步。

### 8.3 复验结果（同四段、同网关，修复后）

| 用例 | 修复前 | 修复后 | 判定 |
|---|---|---|---|
| q3“第 3 段下车人数” | 错绑 subway01，答“2 人 9.0/10.25s” | **第 3 段=v_2e5072…（subway03），答 0 人**；并显式排除“第 1 段（v_df15…）有 2 人下车，属另一段不计入” | **F1 修复** |
| q5 显式附件映射 | 04 / 02 / 03 / 01（错） | **01 / 02 / 03 / 04**，每行带 video_id | **F1 修复** |
| q2 核心结论 | 0 字符（blocker） | 非空：“四段都没有…逐段细看，覆盖完整” | **F2 修复** |
| q3 / q5 核心结论 | q5 为 0 | q3=1801 字、q5=153 字，均非空 | **F2 修复** |
| 覆盖声明 | “已全覆盖” + “未看 0–14s” 并列 | 逐段声明覆盖+“看不清”局限；全覆盖时确定性 footer 正确返空，无矛盾 | **F3 消除** |
| q7 investigate 4v 事件型 | **HTTP 500** | **HTTP 200**；子勘查失败时诚实降 unknown（200），成功时真实取证 366.7s、4 child 带 observed_window 证据、timeline 按附件序 01/02/03/04、dossier 段号 1/2/3/4 | **F4 修复** |

产物：`var/container-2026-11-25-fix/`（`cases/q2/q3/q5.*`、`q2_recheck.*`、`q7_investigate_4v.json`、`q7_investigate_rerun.json`）。

### 8.4 门禁

- `ruff check`（7 产品文件 + 4 测试文件）：通过。
- 新增回归单测：`test_multi_video_executor.py`（+6：sampled 证据/unknown 降级/净化/请求排序/段号/goal）、
  `test_timeline.py`（+2：段号排序/旧行为兼容）、`test_lead_conclusion_054.py`（+3：观察兜底）、
  `test_multisource_footer.py`（新建 6：逐源 footer）。
- 全量 `tests/unit`：仅 2 失败——`test_loop_adapters::test_focus_honours_requested_frame_count`
  **预存环境性**（stash 本次改动后仍失败，与本次无关）；`test_probe_skill_packaging` 因先前 probe
  client.py 改动漂移，已 `python3 scripts/build_probe_skill.py` 重新生成技能包后通过。
- 相关 `tests/contract`（chat_multisource/dossier/investigation/chat_api 等 48 项）：通过。
- 相关 `tests/integration`（multi_video/investigations_api/session_multisource 等）：12 过 10 跳过（网关依赖）。
- 043 架构门禁 WORKTREE + HEAD：通过；033 分发指纹 `--check`：`dbc4c5f9` 不变。
- **预存基线损坏修复**：工作树 `architecture-baseline.json` 曾被回退 060 已评审的
  `HarnessRuntime.run` 记录（对 HEAD 代码本身就失败），已 `git checkout HEAD --` 恢复；本次修复未改任何受冻结符号，无需新评审。

### 8.5 复测新暴露的独立缺陷（非 F1–F4，未修）

**F6（间歇）investigate 子执行器并行 asyncio 竞态**：4 视频 investigate 偶发
`RuntimeError: asyncio.locks.Lock … is bound to a different event loop`，子勘查模型调用失败。
复跑同一请求即恢复正常（366.7s 真实取证），证明是 `_run_children_bounded` 的
`asyncio.run+to_thread` 桥接与子 harness 循环交互的**并发竞态**，非稳定故障，也非本次改动引入
（未触及该桥接/子 provider）。F4 修复后此情形已诚实降级为 200+unknown，不再 500。
**建议**：单独排查子 transport 的 asyncio 锁跨循环绑定（深层异步问题，需专门验证，本轮未动）。

### 8.6 诚实边界

- 复验仍是 4 段 14s 素材、单 build、有限轮次；**不构成准确率结论**。段号修复证明“第 N 段”现在稳定绑定
  附件顺序（q3/q5 确证），但不能外推为所有多视频场景的召回/精度。
- 全部 chat 轮次终态仍 `degraded`（复核/预算/未决问题），这是既有停止门口径，本轮未改；lead 兜底与逐段覆盖
  只改善交付形态与诚实性，不改变降级判定。
- F3 的确定性逐源 footer 已实现并单测覆盖；真实多视频轮次若模型已做全片密扫（无缺口），footer 正确返空，
  覆盖诚实性主要由“逐段覆盖”提示词纪律保证。
