# Plan 058 · 收敛工程计划（地基映射 / P0 清单 / P1 链 / 蓝图修正 / 验证）

> 配套 [spec.md](spec.md)。原则：**先止血→通电一条完整链→GT 门控逐个加算子**。
> 壳子侧 70-80% 已存在，是 activate/wire 不是 greenfield；真新建只有行为原语/静物/ANN/spine（P1）+ 暗房/匹配（P2）。

## 1. 地基映射（实查目录/stage，exists→activate / new→build）

| 能力 | 已有地基（实证） | 性质 | 缺口 |
|---|---|---|---|
| L0 归一化+时基 | 056 `media/normalize`+`catalog/timebase_stage`（28/28 实测） | exists | 接主链 |
| Video Compiler | `catalog/` 18 stage：detect/ocr/asr/embed/stitch/shots/incremental/quality/ready/query/store/artifacts | **activate+wire** | 行为原语/静物/三级 spine stage |
| 检测跟踪 | `perception/`(19py) YOLOX+ByteTrack 风格、D-FINE 适配（权重未拉，6 类兜底） | exists | 拉权重/全片缝合通电 |
| 免费信号 | `signals/`(7py) train_presence/变化面积 | exists | 接编译 |
| Provider 沙箱 | `providers/`(9py) sandbox/signature/security/manifest/base + open_reid/open_mask/open_referring 槽位 | **activate** | 填权重/后端，fail-closed |
| 无状态并发池 | `session/compound.py`（同一 ToolInvocationWrapper，041 parent_invocation_id）+ `superpod/pools` ResourcePools | **wire** | dispatch_parallel_inspect compound skill |
| 上下文逐出 | session VWM `visual_working_memory.py`：keep_recent_tool_messages(L175/502) + 049 FR-011 token 阈值折叠(L649-694，修过 223K) + retraction eviction(L193/442) | **strengthen** | 三区抽象 + fold-rewrite→true removal + L2 挂载 |
| CaseBoard | session/dossier(L3) + hypothesis_tools(043 多假设/可证伪) + entity_tools + loop/ledger/timeline | **extend** | 焦点子图挂载 + Clues 一等实体 |
| 跨机位时空 | loop/camera_topology + region_timeline + region_fusion | **fix+activate** | subject_key 共享（FR-011） |
| 语义检索 | retrieval omni_v1(embeddinggemma-2 768d) | exists | 二进制 ANN 替换 vector_json |
| 数字暗房 | **ABSENT**（ROI 仅 cv2.resize） | **new** | darkroom/ 全建 |
| 四维匹配 | **ABSENT**（open_reid fail-closed 槽位在） | **new** | matching/ 全建 |

## 2. P0 坐实清单 + 修法（12 条，file:line 已核实）

| # | 缺陷 | 位置 | 修法 | 指纹影响 | 测试 |
|---|---|---|---|---|---|
| 1 | `_reply_usage` 读扁平键，cost_entry 写嵌套 | [agent_runtime.py:6033](../../src/panoptes/agent/agent_runtime.py#L6033) vs [:236](../../src/panoptes/agent/agent_runtime.py#L236) | 读 `entry["usage"]["input_tokens"]`，unknown 维度按 0 累加不伪造 | 模块级 helper，run 指纹不变（待门确认） | 改 [test_wrapup_synthesis_055.py:297](../../tests/unit/test_wrapup_synthesis_055.py#L297) 用真 cost_entry() |
| 2 | InvocationError 丢字段细节 | [invocation.py:563](../../src/panoptes/agent/session/invocation.py#L563) | 附 `field_path`+`reason`（取 validator errors 前 N） | session 层，无 run 指纹 | 新增单测：非法参数返回字段路径 |
| 3 | policy._summary 读 hint/detail，载荷是 code/message | [policy.py:65](../../src/panoptes/agent/harness/policy.py#L65) vs [session/runtime.py:2675](../../src/panoptes/agent/session/runtime.py#L2675) | _summary 兼读 code/message；拒绝记 ok=False | harness 层 | 单测：invocation_rejected 摘要非空 |
| 4 | 迭代触顶伪装 ok=True + 前导语泄漏 | [harness/runtime.py:641-654](../../src/panoptes/agent/harness/runtime.py#L641) | 触顶时 ok=False/reason=iteration_cap，last_content 仅作 degraded 兜底文本不当成功终答 | harness 层（050 已评审区，需复核） | 单测：触顶不返回 ok=True |
| 5 | inspect_video_window 无 video_id；提示词教 layout/adaptive_dedup | [agent_runtime.py:2535](../../src/panoptes/agent/agent_runtime.py#L2535) vs [:6284](../../src/panoptes/agent/agent_runtime.py#L6284) | 加 `video_id` 走 _owned_video；layout/adaptive_dedup 实现或从提示词移除；roi nullable | 工具在 run 装配内→run 指纹可能变，显式评审 | 契约：多视频按 video_id 取片；schema↔prompt 对齐 |
| 6 | read_frame_text 忽略 video_id | [agent_runtime.py:4199-4204](../../src/panoptes/agent/agent_runtime.py#L4199) | 按 video_id 解析目标视频，缺省回退 eyes_video | 同上 | 单测：传 video_id 读对应片 |
| 7 | scan_video_segments 不发 session_observations | [agent_runtime.py:3082-3098](../../src/panoptes/agent/agent_runtime.py#L3082) | payload 补 session_observations（对比 3270/3431 口径） | 同上 | 单测：scan 产出观察信封 |
| 8 | detect_window 漏裁 tracks | [session/runtime.py:2515-2517](../../src/panoptes/agent/session/runtime.py#L2515) | tracks 超阈值同裁 + truncated_count | session 层 | 单测：大 tracks 载荷被裁 |
| 9 | recall 存取错配 + 无上限豁免 | [session/runtime.py:2452](../../src/panoptes/agent/session/runtime.py#L2452) + [policy.py:97](../../src/panoptes/agent/harness/policy.py#L97) | 缓存 detect 观察（或不再广告未缓存 obs_id）；同 obs_id 去重 + 单轮软上限 | session/harness | 单测：detect obs 可 recall；重复调用被去重 |
| 10 | A4 走 legacy runtime.run 绕过 VWM→1M 崩溃 | [agent_api.py:1244](../../src/panoptes/platform/agent_api.py#L1244)→[multi_video.py:292](../../src/panoptes/agent/multi_video.py#L292) | 切 T018 `_make_child_investigation_provider`（[agent_runtime.py:1125](../../src/panoptes/agent/agent_runtime.py#L1125)）同一 Session+VWM | 端点接线，run 指纹不变 | 集成：4 路 investigate 0 次 400 |
| 11 | subject_key=claim_id 逐源唯一→跨机位恒不聚类；阴性落融合事件 | [multi_video.py:188](../../src/panoptes/agent/multi_video.py#L188) + [region_fusion.py:440](../../src/panoptes/agent/session/region_fusion.py#L440) | 共享 subject_key（实体/区域级）；阴性→覆盖层 | session 层 | 单测：跨源同 subject 聚类；阴性不进 fused |
| 12 | T010 [X] 实际只 422；test_dbg_055.py；DB 3.9GB | [agent_api.py:1395](../../src/panoptes/platform/agent_api.py#L1395) | 诚实勾选或实现 fan-out；移除调试脚本；DB vacuum/归档 | 无 | 门禁 |

**P0 执行顺序**：先 #1-4（记账+拒绝链，最浅最致命，不碰 run 指纹）→ #5-9（视觉参数面，碰 run 指纹需评审）→ #10-11（结构）→ #12（清理）。每批 ruff+单测+四门。

## 3. P1 通电一条完整链（不铺广度）

```
catalog BUILD 接线（detect_stage→tracklets 入库）
  + 二进制 ANN（sqlite-vec/FAISS 替换 vector_json，去 scan_limit）
  + ONE 原语族（loitering/reentry，中性几何，按机位标定，candidate）
  + 单级 spine（L2，≤1.5K tok/30m）
  + dispatch_parallel_inspect（compound skill，Semaphore 4-6+LPT，≤300字JSON）
  + 三区强化（静态前缀/焦点CaseBoard/物理滑窗）
  + 四层案卷（confirmed/anchored-lead suspected/假设正反证/覆盖阴性）
  → 在 4×HGN 真实素材证明：编译100%覆盖、漏斗真收缩、原语precision实测、案卷非空诚实分层
```
通了再扩展（静物/ASR/OCR/三级spine/更多原语）。**P2 的 GT 门控纪律前移到 P1**：原语 precision 未实测前不承诺漏斗比。

## 4. 对 Gemini 蓝图的修正（已核实，必须采纳）

1. **VWM「假折叠」是稻草人**：session VWM 已折叠+逐出（049 FR-011 修过 223K）。1M 崩溃是 legacy 绕过 VWM。修法=切回 session，不是新建三区物理逐出。Zone C 大部分已实现。
2. **领域标签越界**：「尾随/交接/踩点/反侦察」是刑侦语义，进 packs；内核只出中性几何（头部朝向方差/同路径滞后Δt）。宪法 VII。
3. **信封分两层**：模型-facing 参数扁平化（修 35×）；内部治理信封（tenant/user/trace/budget/invocation）保留。宪法 X/XII。
4. **行为原语/静物是 SD 高噪声候选**：仓库实证站台切片 6→20+ 虚增、植被误检 person、手持机位判据不可靠。原语恒 candidate + 按机位标定 + precision 实测，不预设「100h→38→4」漏斗比。
5. **L_phys「幻觉为零」收口**：无生成幻觉≠无伪影；非刚性目标配准鬼影；静态刚性 ROI（车牌/招牌）最稳。声明改「无生成幻觉，配准伪影可能」。
6. **四维匹配先证空间2**：OSNet GT > omni_v1 后再条件加 Part/局部；不一次建四套。
7. **音频诚实降级**：大量流无音轨；ASR 本机无权重未跑；audio_absent 三态。
8. **loop/ 外科手术退役**：保留 ledger/timeline/entity_tools/camera_topology/trace_answer 跨视频底座；只退死 dispatch/controller。
9. **数字 provisional**：25-40×/244万→25万 继承坏基线，P0 后重测；100h walkthrough=情景推演非能力宣称。
10. **蓝图漏四门/指纹/双语/租户/无GT不宣称**：每阶段必挂，14 工具收敛动 dispatch 指纹需显式评审。

## 5. 验证计划

- **单元/契约**：每条 P0 修复配回归测试；ruff check src tests；pytest tests/unit -q。
- **四门**：`scripts/dispatch_fingerprint.py --check`；`scripts/check_session_architecture.py --check --tree WORKTREE`；`scripts/check_i18n.py --check`；`bash scripts/check-secrets.sh`。受指纹符号（runtime.run/handle_turn）变更显式评审入 baseline，count_growth=0。
- **真实复跑**：4×HGN 30m（`rg_a682a20015534ddb`，v_a98cf37998353d1d/v_a3d17606682ee280/v_18126bb635a615a6/v_4d9cff9f805b373c）。
  服务器需 `PANOPTES_MODEL_URL_ALLOWED_HOSTS=st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com`。
  P0 后重测干净基线（0 崩溃/0 拒绝/记账对账 calls.jsonl <5%）；P1 测编译覆盖/漏斗/原语 precision/案卷分层。
- **GT 门控（P2）**：20-30 组真实跨机位同人/异人 GT → OSNet vs omni_v1 Rank-1/mAP；暗房真实模糊车牌 OCR 提升率。无提升不默认开启。
- **诚实**：无独立 GT 不宣称准确率/召回/降误报；占用是估计；候选非定罪；enhanced 非原始证据。

## 6. 风险

- **并发编辑**：用户在 antigravity 跑 Gemini 同仓库。本轮核实目标代码文件无并发改动（新增 19 文件全是 005 UI 截图 PNG）。每批改动前复查 mtime/git status，绝不 git add -A。
- **服务器在跑**：PID 97819 跑修复轮代码。改代码后需重启才生效；重启杀在飞任务（AGENTS 红线），验证前确认无在飞任务。
- **广度陷阱**：20+ 模型是「一套一套没效果」风险源。GT 门控逐个加，一次一个算子。
- **工程量**：P1 壳子侧是 activate 比 greenfield 快，但新原语/ANN/spine 仍需真实验证；不承诺 2 周铺完。