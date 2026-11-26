# Feature Specification: 在线视频运行时（Live Video Runtime）

**Feature Branch**: `017-live-video-runtime`

**Created**: 2026-10-31

**Status**: Draft

**Input**: User description: "把现有的'上传视频→跑任务→出报告'扩展出一条常驻在线链路：接入多路实时视频流，在边缘持续产出结构化观测与原语事件，把'值得看'的时刻连同前因片段送到中心，在值班台上形成可确认/可驳回的告警，并在断网、相机失效、模型不可用时如实降级。这是'值班员'形态的地基；本规格只覆盖 O0 在线底座，不含跨机位身份、原语库全量与评测体系全量。"

---

## 背景与定位

现有平台的能力是**离线取证**：上传一段视频 → 起一个任务 → 跑 P0–P6 → 出一份双语报告。
这条链路成熟、可审计、可重跑，但它回答的是"这段视频里发生了什么"，而不是"**现在**发生了什么"。

"通用 video agent（值班员）"需要的是另一条链路：

```
常驻流 → 每秒观测 → 原语状态 → 事件 → 告警 → 人审 → 反馈
```

两条链路的差别不是"加急"，而是**数据面不同**：

| 维度 | 离线（现有） | 在线（本规格） |
|---|---|---|
| 输入 | 一个文件 | N 路持续流 |
| 生命周期 | 任务级（分钟） | 进程级（7×24） |
| 状态 | 每次运行独立 | 每相机有持续状态 |
| 产物 | 报告（结案） | 告警（进行时）+ 证据片段 |
| 失败语义 | 任务失败 | **不能失败**——断流/丢帧/模型不可用都要降级并声明 |

本规格交付 O0：**一条真实相机、端到端可演示、有数字**的在线闭环。
它不做"更多场景"，只做"让场景能在线跑起来"的地基。

---

## 范围与边界

### 本规格做什么（In Scope）

- **流接入**：RTSP（主）+ HLS（用于公开流与回放验证）+ 本地模拟流；断流重连、PTS→墙钟对齐、时钟偏差告警。
- **环形缓冲与取证**：包级 30–120 s 环形缓冲；触发后回捞"前 10–30 s + 后 10 s"；切片重封装（优先不转码）；证据片段哈希与元数据。
- **边缘感知与观测**：复用现有检测/跟踪；产出 1 Hz 结构化观测与 tracklet；**不传原始视频**。
- **原语（首批 6 个）**：`P01 presence`、`P02 dwell`、`P04 direction`、`P09 crowd`、`P12 cross_line`、`P16 occlusion`。
- **事件（v5 骨架）与生命周期**：事件键、去重、升级、静默期、关闭；证据三元组或 `verification-failed`。
- **相机与站点实体**：台账、标定（区域/线/方向场）、配置版本与变更标记。
- **告警与值班台（最小）**：告警队列、证据查看、确认/驳回、快捷键；SSE 推送。
- **断网自治与补传**：边缘本地库 + 队列；恢复后幂等补传；冲突保留双方。
- **降级与可观测**：相机健康、模型不可用、背压丢帧、覆盖率声明；基础指标与成本台账。
- **双 profile 部署**：`edge`（小站点/盒子）与 `central`（集中解码）同一份代码。
- **首批验证场景（包级配置，不在本规格实现细节）**：区域闯入、逆行、滞留。

### 本规格不做什么（Out of Scope）

- ❌ **跨机位身份/ReID/MTMC**（→ `019-identity-and-mtmc`）。
- ❌ **17 个原语全量与场景包 v2/事件 v5 全量字段**（→ `018-event-primitives-and-packs`）。
- ❌ **评测体系全量（GT 工具、影子模式、漂移、泛化）**（→ `020-live-eval-and-duty-ops`）；本规格只要求"能出 FA/24h 与覆盖率"的**最小**口径。
- ❌ **Zone Studio 画布**、轨迹沙盘、案卷中心（本规格只给 API 与最小值班台）。
- ❌ **全城/多站点级联**、GB28181 协议栈自研（走外部网关转 RTSP）。
- ❌ **人脸识别、车牌识别、步态识别、跨机位身份断言**。
- ❌ **安全联锁（GPIO 急停等）**——只输出"请求信号"，执行由客户既有安全 PLC 负责。
- ❌ **音频分析**、热成像、PTZ 主动跟踪。
- ❌ **"预测/预判"**：本规格只做"可观测状态的检测与分级"，不承诺提前量。

---

## 术语与口径（本规格内唯一含义）

| 编号 | 含义 | 备注 |
|---|---|---|
| **L0 免费信号** | 零模型本地计算（帧差/SSIM/单应/光流） | 全量帧，用于时间导航 |
| **L1 粗筛** | 窗口级判读 | 本规格只复用，不改 |
| **L2 聚焦审问** | 局部帧 + 定向提问 | 同上 |
| **L3 视觉增强** | ROI 裁切/超分 | 本规格只做中央凹裁片 |
| **L4 测量收口** | 确定性测量 | 事件定型依据 |
| **SLO-1 首警** | 原语触发 → 告警落库（**不含 VLM**） | p95 ≤5 s |
| **SLO-2 复核** | 首警 → VLM 裁决完成（异步） | p95 ≤60 s |
| **相机健康** `health` | `online / offline / degraded / frozen / occluded / blurred / shifted`（**7 值，无 `error`**） | 非 `online` 一律抑制"未检出"结论（FR-035）；异常原因写 `reason`，不另开状态 |
| **FA/24h/路** | 每路每天待复核告警条数 | 最小口径，完整评测见 020 |
| **覆盖声明** | 本条结论"看了多少、哪里没看" | 断流/丢帧/未采样必须写入 |
| **证据状态** `evidence_state` | `suspected / confirmed / refuted / verification-failed` | 回答"这条结论有多可信"，落在 `live_events`（FR-015/016） |
| **处置生命周期** `lifecycle` | `open → acknowledged → dispatched → reviewing → resolved / false_positive`（**6 值**） | 回答"人走到哪一步"，落在 `alerts`（FR-018/026），`escalated` 是标记不是状态 |
| **展示态** `display_state` | 由上面两者算出的**唯一用户态短语**（24 格矩阵，见 data-model §3.4） | UI/报告/日报只渲染它，前端不得自拼状态词 |

> **两者正交，禁止合成一个可写枚举**：证据状态决定"能不能进报告正文"，处置状态决定"工单走到哪"。
> 典型组合：`confirmed + open`（待派单）、`suspected + dispatched`（派单时必须注明"未测量"）。
> **合并"读"可以**（`display_state` 矩阵），**合并"写"不行**（并发覆盖 + 审计断链）。
> 2026-11-01 由 `/speckit-analyze` 明确定义（原 data-model §3.2 把两者画成一条链）。

> 本规格把 `00`/宪法的 L0–L4 作为唯一编号；`02` 的审思通路称 R1/R2/R3，第三方报告的称 S0–S3。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 接入一路真实流并让它 24 小时不掉线 (Priority: P1)

运维在值班台登记一个站点与一路相机（名称、RTSP 地址、分辨率/码率、区域与方向场），
启动边缘运行时。此后该相机持续被采集、检测、跟踪、计算原语，值班台能实时看到画面缩略、
目标框与"当前原语状态"。中途拔网线、相机重启、码流中断，系统都能自行恢复，并在界面上如实显示。

**Why this priority**：没有"持续在线"，后面所有能力都不成立。这是整个在线形态的入口。

**Independent Test**：只部署这一条流，不做告警，观察 24–72 小时：连接状态、恢复次数、
内存/CPU、观测落库条数。可独立演示与验收。

**Acceptance Scenarios**：

1. **Given** 一路可用的 RTSP 流与已登记的相机，**When** 启动 `panoptes live`，**Then** 30 秒内在值班台看到画面与目标框，且 `/api/cameras/{id}/health` 返回 `online`。
2. **Given** 运行时已稳定运行，**When** 断开网络 60 秒后恢复，**Then** 系统自动重连（≤10 秒）且不产生重复事件，界面显示"已恢复"与断流时长。
3. **Given** 相机断电 5 分钟后恢复，**When** 恢复推流，**Then** 系统重新建立连接，且把断流区间写入该相机当天的覆盖缺口。
4. **Given** 连续运行 24 小时，**When** 查看进程指标，**Then** 常驻内存相对起始增长 <5%，无人工干预的重启次数为 0。

---

### User Story 2 - 告警自带"前因"，值班员 5 秒内能判断 (Priority: P1)

画面里有人在禁区内滞留超过阈值。系统在 1 秒内把"事件 + 证据"推到值班台：
触发前 10 秒的连续片段、3 张中央凹裁片、结构化测量（滞留时长、区域名、目标轨迹），
以及模型原话（或"未复核"）。值班员不用去翻录像，就能判断"要不要派人"。

**Why this priority**：监控最大的痛点不是没看到，而是"看到时前因已经过去了"。没有前因回捞，
值班员必须回看录像，处置就会从 5 秒变成 5 分钟。

**Independent Test**：用本地模拟流构造一次滞留，测量"触发时刻 → 值班台可见"的延迟与
"前因片段是否完整覆盖触发前 10 秒"。可独立演示。

**Acceptance Scenarios**：

1. **Given** 已配置"禁区内滞留 ≥10 秒"的规则，**When** 目标滞留到第 10 秒，**Then** 告警在 5 秒内出现在队列，且首屏可见触发前至少 10 秒的连续画面。
2. **Given** 一条告警已生成，**When** 值班员点开，**Then** 看到完整证据三元组：帧区间 + 测量值（滞留秒数等）+ 模型原话；若模型未复核，显示"未复核"而不是空白。
3. **Given** 同一目标在同一区域连续滞留 3 分钟，**When** 事件收敛，**Then** 只产生 **1 条**事件（含多次升级），而不是每帧一条。
4. **Given** 一条告警被值班员标为误报，**When** 同点位同类型在静默期（默认 10 分钟）内再次触发，**Then** 不重复弹窗，但事件仍入库并标记"已静默"。

---

### User Story 3 - 断网时边缘照常报警，恢复后不重不漏 (Priority: P1)

站点网络中断。边缘盒子继续拉流、检测、计算原语、本地报警，把证据片段写入本地磁盘并排队。
网络恢复后，事件与片段按序补传，中心不会收到重复事件，也不会丢事件；冲突（同 ID 不同内容）保留双方。

**Why this priority**：安防现场断网是常态。如果断网等于失明，这套系统在客户那里第一天就会被判死。

**Independent Test**：用 `tc` 或直接拔网线注入 1 小时断网，统计本地告警条数、补传条数、
重复条数与补传耗时。可独立验收。

**Acceptance Scenarios**：

1. **Given** 边缘与中心断开，**When** 发生一次真实事件，**Then** 边缘本地生成告警并落盘，界面（本地）可见。
2. **Given** 断网 1 小时后恢复，**When** 补传启动，**Then** 所有事件与证据在 5 分钟内补传完成，且中心侧重复事件数为 0。
3. **Given** 同一条事件在边缘与中心内容不同（版本/参数不一致），**When** 同步，**Then** 保留双方并写入冲突记录，不覆盖、不静默丢弃。

---

### User Story 4 - 相机坏了，系统要说"看不见"，而不是"没事" (Priority: P2)

相机被挡住、失焦、位置偏移、画面冻结或严重偏色。系统在 1 分钟内识别为 `degraded`，
停止基于该相机的"未检出"结论，并在值班台与日报里如实标注"该时段不可用"。

**Why this priority**：把"看不见"写成"没有"，是这个行业最危险、也最常见的失真。宪法 V 要求
任何降级都必须可见。

**Independent Test**：用遮挡物/失焦/冻结帧注入，检查状态迁移与事件结论是否被正确抑制。

**Acceptance Scenarios**：

1. **Given** 相机画面被完全遮挡，**When** 持续 30 秒，**Then** 相机状态变为 `degraded`，值班台显示原因，且期间不产生"未检出"结论。
2. **Given** 画面冻结（同一帧重复），**When** 持续 60 秒，**Then** 系统标记 `frozen` 并把该区间写入覆盖缺口。
3. **Given** 相机 NTP 偏差超过 200 ms，**When** 事件生成，**Then** 事件被标记"时间不可信"，且跨机位/跨事件关联不使用该时间戳。

---

### User Story 5 - 每一路每天花多少钱、看了多少，能算出来 (Priority: P2)

管理者需要知道：100 路规模下，每路每天的带宽、存储、模型调用与人工复核量分别是多少，
以便报价与容量规划。

**Why this priority**：在线形态的商业模式由"每路每天成本"决定；算不出来就无法报价，也无法优化。

**Independent Test**：跑 24 小时，导出成本台账，与手工统计对账（误差 ≤±20%）。

**Acceptance Scenarios**：

1. **Given** 连续运行 24 小时，**When** 导出成本台账，**Then** 每路每天的观测字节数、片段字节数、VLM 调用次数与 token 数、告警条数均可查。
2. **Given** 某租户设置了每日 token 上限，**When** 达到上限，**Then** 停止调用 VLM 并降级为"规则判定 + 未复核"，不静默超支。

---

### User Story 6 - 同一份代码，既能跑在盒子上，也能跑在机房 (Priority: P2)

小站点部署一台边缘盒子（4–8 路），大站点在机房集中解码（32 路以上）。
两种形态使用同一份运行时与同一套契约，只是 profile 不同。

**Why this priority**：客户现场形态差异极大；两套代码意味着两套 bug。

**Independent Test**：同一镜像分别以 `edge` 与 `central` profile 启动，跑同一批测试流，产出可比。

**Acceptance Scenarios**：

1. **Given** 同一镜像，**When** 以 `edge` profile 启动，**Then** 启用本地缓存与本地告警，上行只发观测与裁片。
2. **Given** 同一镜像，**When** 以 `central` profile 启动，**Then** 直接拉多路流并把观测写入中心库，行为与边缘一致（除本地缓存策略）。
3. **Given** 两种 profile 的事件，**When** 对比同一段测试流，**Then** 事件集合一致（允许时间戳毫秒级差异）。

---

### Edge Cases

- **流地址失效/凭据过期**：必须报"鉴权失败"，不得当作"无画面"或"未检出"。
- **同一相机被重复登记**（两个 ID 指向同一地址）：启动时检测并拒绝，避免重复计费与重复告警。
- **系统时间被回拨/前跳**：检测到单调时钟异常时，暂停事件定性并标记该时段。
- **磁盘写满**：先丢最旧的环形缓冲，再拒绝新片段，并上报；不得静默停止。
- **单路码流分辨率突变**（切子码流/主码流）：标记配置变更，暂停该相机事件直到重新标定确认。
- **大量目标（>100 人）**：降级为抽样跟踪并声明"计数不精确"。
- **同一事件被两个人同时确认**：以先到为准，另一人看到"已被处理"，不产生双派单。
- **中心不可达但边缘时钟正确**：事件在本地按墙钟排序，补传后不重排。
- **VLM 返回空/超时/拒答**：事件标 `verification-failed`，进入人工队列，不标"无异常"。

---

## Requirements *(mandatory)*

### Functional Requirements

#### A. 接入与流

- **FR-001**: 系统 MUST 支持 RTSP 拉流；SHOULD 支持 HLS（公开流与回放验证）；MAY 支持本地模拟流（文件循环推流）。
- **FR-002**: 系统 MUST 在断流后自动重连（指数退避，首次重试 ≤2 s），并记录每次断流的起止与原因。
- **FR-003**: 系统 MUST 把解码时间戳（PTS）映射到墙钟，并记录映射误差；MUST NOT 用"当前系统时间"代替帧时间。
- **FR-004**: 系统 MUST 检测 NTP/时钟偏差：>200 ms 告警，>1 s 时该相机事件标记"时间不可信"。
- **FR-005**: 系统 MUST 在登记相机时校验唯一性（同一 RTSP 地址不得重复登记），并校验地址可达性。
- **FR-006**: 系统 MUST 支持每相机独立的采样策略（默认 3–5 fps 检测，运动门控可降），并记录实际采样率。

#### B. 缓冲与取证

- **FR-007**: 系统 MUST 维护**包级**环形缓冲（默认 60 s，可配 30–120 s），MUST NOT 在内存中常驻解码帧。
- **FR-008**: 系统 MUST 支持触发后回捞"前 10–30 s + 后 10 s"的连续片段，p95 ≤2 s 内可播放。
- **FR-009**: 片段 MUST 优先采用流拷贝重封装（不转码）；若必须转码，MUST 记录转码参数与耗时。
- **FR-010**: 证据片段 MUST 计算内容哈希并与事件绑定；MUST 可校验未被篡改。
- **FR-011**: 环形缓冲 MUST 按 GOP 对齐，保证回捞的首帧可解码（不得花屏）。
- **FR-012**: 系统 MUST 在磁盘不足时按"最旧优先"淘汰缓冲与片段，并写入告警；MUST NOT 静默停止写入。

#### C. 观测与事件

- **FR-013**: 系统 MUST 产出每秒一次的结构化观测（时间、相机、目标 ID、类别、框、速度/朝向、区域、活动原语、质量分）。
- **FR-014**: 系统 MUST 以 tracklet 为单位存储轨迹与属性，MUST NOT 存储逐帧全量观测（容量纪律）。
- **FR-015**: 事件 MUST 采用 v5 骨架：开放 `event_type` + `primitives[]` + `capability_tier` + `coverage` + `state`。
- **FR-016**: 每条事件 MUST 携带证据三元组（帧区间 + 测量值 + 模型原话）**或**显式 `state=verification-failed` 及原因。
- **FR-017**: 事件 MUST 有稳定去重键 `(camera_id, subject_key, event_type)`，并在活动窗口内合并；MUST NOT 逐帧重复产生事件。
- **FR-018**: 事件 MUST 支持生命周期：`open → acknowledged → dispatched → reviewing → resolved | false_positive`，以及 `escalated`。
- **FR-019**: 事件 MUST 声明覆盖：观测时长、采样率、断流区间、丢帧比例；MUST NOT 把"没看到"写成"没有"。
- **FR-020**: 事件 MUST 绑定产生它的规则/包版本与模型版本，便于回放与归因。
- **FR-021**: 系统 MUST 支持"未知/看不清"作为合法结论（`uncertain`），MUST NOT 强行二选一。
- **FR-022**: 首批原语 MUST 至少实现 `P01 presence / P02 dwell / P04 direction / P09 crowd / P12 cross_line / P16 occlusion`；SHOULD 实现 `P10 static_object`（遗留物/抛洒物候选）。所有原语 MUST 输出确定性测量（同输入同输出）。

#### D. 告警与处置

- **FR-023**: 告警 MUST 带优先级/严重度，并按严重度 + 时间排序。
- **FR-024**: 值班台 MUST 支持一键确认与一键驳回，且操作 ≤5 s（含网络与渲染）。
- **FR-025**: 驳回 MUST 记录原因类别（同形物/语义合法/看不清/其他），并进入反馈队列；
  **被驳回的事件 MUST NOT 再次进入实时推送队列**（只入库、可查询），后续同键事件按静默期处理。
  〔借鉴 NVIDIA VSS：`rejected` 不产生实时事件流，误报在源头掐断〕
- **FR-026**: 同一事件 MUST 只允许一次派单；并发确认以先到为准。
- **FR-027**: 告警推送 MUST 支持 SSE（Web）；MAY 支持 Webhook；推送失败 MUST 重试并记录。
- **FR-028**: 静默期 MUST 可配置（默认 10 分钟），且静默期内事件仍入库、仍计入统计。
- **FR-029**: 系统 MUST 提供事件回放：片段 + 帧 + 测量 + 模型原话，可定位到秒。

#### E. 多租户、权限与审计

- **FR-030**: 相机、站点、事件、片段 MUST 按 `tenant_id` 隔离；跨租户访问 MUST 返回同形 404。
- **FR-031**: 系统 MUST 支持相机级权限（谁能看哪几路），且权限变更即时生效。
- **FR-032**: 系统 MUST 审计"谁在何时看了哪段视频/哪个片段"，并支持按人/按相机查询。
- **FR-033**: 片段访问 MUST 使用短时签名令牌，MUST NOT 暴露可直接猜测的对象路径。
- **FR-034**: 系统 MUST NOT 存储人脸特征向量；默认不提供人脸检索能力（L0 形态）。

#### F. 可靠性与降级

- **FR-035**: 相机离线/冻结/遮挡/失焦/偏移 MUST 映射为 `offline|frozen|occluded|blurred|shifted`，并抑制基于该相机的"未检出"结论。
- **FR-036**: 模型/网关不可用 MUST 产出 `verification-failed` 或降级为规则判定，MUST NOT 静默丢弃事件。
- **FR-037**: 处理跟不上 MUST 主动丢帧并记录 `frame_drop_ratio`；MUST NOT 无界排队导致内存增长。
- **FR-038**: 断网时边缘 MUST 自治运行（本地库 + 本地队列 + 本地告警），恢复后 MUST 幂等补传。
- **FR-039**: 补传冲突 MUST 保留双方并记录，MUST NOT 覆盖或静默丢弃任一侧。
- **FR-040**: 进程崩溃 MUST 在重启后恢复相机订阅与未完成事件状态；MUST NOT 重复派单。
- **FR-041**: 系统 MUST 提供 `/live` 与 `/ready`；单相机健康 MUST 可查（含最后成功帧时间）。
- **FR-042**: 系统 MUST 在启动时做前置检查（源可达、磁盘余量、时钟偏差、模型可用），不通过则拒绝启动或降级并声明。

#### G. 可观测与成本

- **FR-043**: 系统 MUST 暴露基础指标（每相机 fps/延迟/丢帧、事件计数、告警计数、队列长度），文本格式可供抓取。
- **FR-044**: 系统 MUST 记录每路每天的观测字节、片段字节、VLM 调用次数与 token 数。
- **FR-045**: 系统 MUST 支持租户级每日 token/调用预算；达限 MUST 降级并声明，MUST NOT 静默超支。
- **FR-046**: 系统 MUST 记录每个事件的生成耗时（原语→告警）与复核耗时，供 SLO 统计。
- **FR-047**: 系统 MUST 能导出"当天覆盖缺口"（断流、丢帧、未采样时段）供报告与对账。

#### H. 配置与部署

- **FR-048**: 相机配置（区域/线/方向场/阈值）MUST 版本化；变更 MUST 记录操作者、时间与差异。
- **FR-049**: 相机镜头/位置/分辨率变化 MUST 标记"需重新标定"，并暂停该相机的自动事件直到确认。
- **FR-050**: 规则变更 MUST 支持热更新（≤5 s 生效）与回滚；MUST NOT 需要重启进程。
- **FR-051**: 系统 MUST 支持 `edge` 与 `central` 两种 profile，同一镜像、同一契约。
- **FR-052**: 系统 MUST 支持"用最近 10 分钟历史片段做干跑"（验证阈值/规则是否合理，不产生真实告警）。
- **FR-053**: 系统 MUST 提供部署自检命令（源可达、权限、磁盘、时钟、模型），输出可读结论。

#### I. 双语、合规与许可

- **FR-054**: 所有用户可见字符串（事件名、状态、按钮、错误、处置指引）MUST 中英双语，缺一即为回归。
- **FR-055**: 事件名与处置指引 MUST 来自场景包的双语词条，MUST NOT 在代码中硬编码领域词。
- **FR-056**: 系统 MUST 在界面上明示"辅助线索，不作为执法/处分依据"，且不做责任认定。
- **FR-057**: 依赖与模型 MUST 通过许可白名单审计（Apache-2.0/MIT/BSD/ISC/MPL-2.0）；AGPL/GPL/CC-BY-NC MUST NOT 进入运行时。
- **FR-058**: 系统 MUST 支持按租户配置数据保留期（观测/片段/审计），并支持"立即删除某相机全部数据"。

#### J. 执行模型、三段职责与背压（2026-11-09 补充）

> 来源与理由见 [revisions/2026-11-09-online-execution-and-vss-three-stage.md](./revisions/2026-11-09-online-execution-and-vss-three-stage.md) §A–§J。
> 本节**不改** SLO-1 / SLO-2 的数值，也不改 `evidence_state`、`lifecycle`、`display_state`、相机健康 7 值的取值集合；
> 它补的是"同一份测量怎么被两种外壳共用、三段各自允许说什么、慢下来时怎么退化"。

- **FR-059**: 同一测量量（间隙、停留、速度、面积、轨迹一致性）在离线链路与在线链路上 MUST 调用**同一实现**；MUST NOT 为在线另写一份几何/间隙/停留计算。验收：同一片段走两条链路，测量值差异为 0（允许浮点末位）。
- **FR-060**: 语义复核 MUST 复用 **031** 的裁决契约（三态、判据、失败原因分类）；MUST NOT 另造第四套三态词。
  **两套词表分工（2026-11-09 交叉核对后固定）**：
  - `live_verifications.verdict`（裁决结果）MUST ⊆ 031 的 `{confirmed, rejected, unreviewed}`，枚举只允许从 `src/panoptes/agent/verdict.py` 取；
  - `live_events.evidence_state`（对外证据状态）MUST ⊆ `{suspected, confirmed, refuted, verification-failed}`，它是**由 verdict + 失败原因派生**的对外状态，不是第二套裁决词；
  - 派生映射（唯一合法方向，MUST 可测）：`confirmed→confirmed`；`rejected→refuted`；`unreviewed` 且无失败原因→`suspected`；`unreviewed` 且有 `reason`→`verification-failed`。
  `suspected` **不得**出现在 `verdict` 列里（031 没有这个裁决值），`verdict` 也**不得**写 `refuted`。
- **FR-061**: 复核 MUST 走**有界队列 + 降级**：队列满时先降复核精度（帧数 8→4→2），再跳过复核并标 `verification-failed(reason=queue_overflow)`；MUST NOT 阻塞告警落库/推送，MUST NOT 丢弃候选。
- **FR-062**: 冷却期内若事件**升级**（例如"滞留"升级为"倒地"），系统 MUST 新开告警；MUST NOT 被冷却窗吞掉。
- **FR-063**: 三段职责 MUST 分离：段①（感知）只出候选与置信，MUST NOT 输出语义结论（如"发生了事故"）；段②（测量）只出数值与几何有效性；语义定性只允许来自段③。
- **FR-064**: SLO-1（首警 p95 ≤5 s）MUST 只覆盖段①②；段③（VLM 复核）MUST 异步执行，MUST NOT 出现在告警落库/推送路径上。
- **FR-065**: 前因回捞的片段起始 MUST ≤ 触发时刻 −10 s（允许因 GOP 对齐更早），MUST NOT 晚于；额外获得的时长 MUST 记入事件。
- **FR-066**: 冷却窗 MUST 可配置，且每次命中 MUST 落库（`cooldown_hit`）；"为什么没报警" MUST 可回答。
- **FR-067**: 候选与告警 MUST 分表存储：候选是机器观测产物、告警是人处理对象；候选 MUST 在 SLO-1 内独立落库，MUST NOT 等复核结果。
- **FR-068**: 运行指标 MUST 以分钟粒度落库（帧数/丢帧/丢帧比、候选数、复核尝试/跳过/跳过比、队列深度 p95、解码延迟 p95），并 MUST 足以算出 FA/24h、复核率、丢帧率。
- **FR-069**: 任何"24 小时"量级指标若来自回放折算，MUST 显式标注"回放折算，非真实 24 小时运行"，并携带 `basis=replay|live`；MUST NOT 把折算值写成实测运行值。
- **FR-070**: 在 FR-037（主动丢帧 + `frame_drop_ratio`）之上，MUST 额外记录**复核跳过比** `verification_skipped_ratio` 并进日报；MUST NOT 用"跳过复核"掩盖"没看"。**去重说明**：本条的丢帧部分不重复定义，以 FR-037 为准。

### Key Entities

- **Site（站点）**：`id, tenant_id, name, timezone, geo`。一个站点包含多路相机。
- **Camera（相机）**：`id, site_id, name, stream_ref（不存明文口令）, profile（分辨率/码率/编解码）, config_version, state`。
- **CameraConfig（标定与规则配置）**：`zones[]（多边形/绊线/方向场）, calibration（单应/标尺）, thresholds, version, updated_by`。
- **CameraState（运行状态）**：`health ∈ online|offline|degraded|frozen|occluded|blurred|shifted, last_frame_at, clock_offset_ms, fps_actual, drop_ratio`。
- **Tracklet（轨迹片段）**：`camera_id, t_start, t_end, class, polyline, attrs, crops[], quality`。
- **Observation（1 Hz 观测）**：`t, camera_id, subject_key, bbox, velocity, zone, active_primitives, quality`。
- **LiveEvent（在线事件）**：`event_type, capability_tier, primitives[], subjects[], scene, evidence{frames,clip,measurements,quotes}, coverage, state, dedup_key, rule_version, model_version`。
- **Alert（告警）**：`event_id, severity, status, assignee, acknowledged_at, resolution`。
- **EvidenceClip（证据片段）**：`event_id, uri, sha256, t_start, t_end, fps, codec, transcode(bool)`。
- **WatchRule（常驻规则）**：`camera_id, primitive_ids[], params, threshold_profile, enabled, version`。
- **CostLedger（成本台账）**：`day, camera_id, observation_bytes, clip_bytes, vlm_calls, tokens_in, tokens_out`。
- **Candidate（候选，段①②产物）**：`candidate_id, camera_id, t_s, type, zone_id, source∈free_signal|detector|rule, measurement{...}, measurement_valid`。**无结论字段**（FR-063）。
- **Verification（复核，段③产物）**：`verification_id, candidate_id, verdict∈confirmed|rejected|unreviewed`（**031 的三值，不含 `suspected`**）, reason, model_quote, frames[], evidence_ids[], latency_ms, prompt_version`（复用 031，FR-060）。
- **LiveAlert（在线告警，对外唯一对象；表 `live_alert_state`，**不叫** `live_alerts`——平台已有独立的 `alerts` 表）**：`alert_id, camera_id, type, zone_id, first_t, last_t, cooldown_hit, escalation_count, evidence_state, lifecycle, display_state`（FR-067）。
- **RuntimeMetric（分钟粒度运行指标）**：`camera_id, minute, frames_seen, frames_dropped, frame_drop_ratio, candidates, verifications_attempted, verifications_skipped, verification_skipped_ratio, queue_depth_p95, decode_latency_ms_p95`（FR-068）。

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 单路 1080p RTSP 连续运行 **72 小时**，无人工干预的重启次数为 **0**，常驻内存相对起始增长 **<5%**。
- **SC-002**: 首警延迟（SLO-1，不含 VLM）在 ≥200 条真实/半真实事件上 **p95 ≤5 s**、p50 ≤2 s。
- **SC-003**: 前因回捞：从触发到"触发前 10 s 片段可播放" **p95 ≤2 s**，首帧花屏率为 **0**。
- **SC-004**: 上行带宽：观测流 **≤2 KB/s/路**，含裁片均值 **≤30 KB/s/路**（7 天均值）。
- **SC-005**: 断网 1 小时后恢复，**100%** 事件与片段在 **≤5 分钟**内补传完成；中心侧重复事件数为 **0**。
- **SC-006**: **100%** 的 live event 具备证据三元组或显式 `verification-failed` 及原因；无证据却显示为"已确认"的案例为 **0**。
- **SC-007**: **100%** 的事件带覆盖声明；把断流/丢帧/未采样写成"未检出/无异常"的案例为 **0**。
- **SC-008**: 注入时钟偏差（+250 ms / +1.5 s）、相机遮挡、失焦、冻结各 5 次，**100%** 被正确标记并触发降级；静默失败为 **0**。
- **SC-009**: 事件收敛：3 分钟连续滞留产生 **1 条**事件（允许多次升级记录）；同一事件的重复派单数为 **0**。
- **SC-010**: 单台 x86（8 核）或 Orin NX 级设备，在 **4 路 1080p @5 fps** 下稳定运行，CPU ≤70%、常驻内存 ≤2 GB；8 路时给出实测上限而非估算。
- **SC-011**: 背压：负载提升到 2 倍时，系统主动丢帧并如实上报 `frame_drop_ratio`，内存增长 <10%，无阻塞卡死。
- **SC-012**: 配置热更新 **≤5 s** 生效，回滚 **≤5 s**；变更后 1 分钟内事件行为随之改变（可在干跑中验证）。
- **SC-013**: 值班台首屏 **≤3 s**（局域网），单条告警从点击到完成确认/驳回 **≤5 s**。
- **SC-014**: 成本台账与手工对账误差 **≤±20%**；超出租户预算却未降级的情况为 **0**。
- **SC-015**: 跨租户访问成功案例 **0**；未授权片段访问成功案例 **0**；日志/证据出现密钥的案例 **0**。
- **SC-016**: 审计可回答 **100%** 的"谁在何时看了哪段片段"抽查。
- **SC-017**: 用户可见字符串双语完备率 **100%**，缺翻 **0**。
- **SC-018**: 许可审计通过：运行时不包含 AGPL/GPL/CC-BY-NC 依赖或权重；`scripts/audit_model_licenses.py` 零阻塞项。
- **SC-019**: 同一镜像以 `edge`/`central` 两种 profile 跑同一段测试流，事件集合一致率 **100%**（允许毫秒级时间差）。
- **SC-020**: 部署自检命令能在 **30 s** 内对"源可达/权限/磁盘/时钟/模型"给出可读结论，且结论与实际一致（人为制造 4 类故障各验证一次）。
- **SC-021**: 首批 3 个场景（区域闯入/逆行/滞留）在自有测试集上能给出 **FA/24h/路** 与覆盖率的数字（不要求达标，要求**可测**且口径固定）。
- **SC-022**: 系统在 VLM 网关完全不可用时仍能产出"规则判定 + 未复核"事件，业务不中断；标成"无异常"的案例为 **0**。

#### 执行模型与三段（2026-11-09 补充，全部 `provisional`）

- **SC-023**: 同一片段分别走离线与在线链路，**测量值差异为 0**（浮点末位容差）；任一差异非零即失败。
> **"候选"的构成单元（SC-024 的可测前提，2026-11-09 补口）**：一个候选 = 一次"规则命中 × 主体 × 时间窗"的产物，去重键 `(camera_id, subject_key, event_type, window_start)`；同一主体在同一窗口内重复命中只算一个候选。

- **SC-024**: VLM 全下线 **10 分钟**期间，候选 **100%** 落库且 **100%** 标 `verification-failed`；漏告警数为 **0**。
- **SC-025**: 冷却期内发生的**升级**事件 **100%** 新开告警；被冷却吞掉的升级数为 **0**。
- **SC-026**: 前因回捞片段起始 **≤ 触发点 −10 s**（可更早）；晚于触发点 −10 s 的案例数为 **0**。
- **SC-027**: 四张运行表在 24 h **回放**后能算出 FA/24h、复核率、丢帧率、复核跳过率，且与手工核对误差 **≤10%**。
- **SC-028**: 两套词表都不得越界——`verdict` 取值集合 ⊆ `{confirmed, rejected, unreviewed}`（031 三值），`evidence_state` 取值集合 ⊆ `{suspected, confirmed, refuted, verification-failed}` 且每个值都能由 FR-060 的映射从 verdict 派生；两列互相串词（`verdict` 出现 `suspected`/`refuted`，或 `evidence_state` 出现 `rejected`/`unreviewed`）即失败。

---

## 宪法对照（供 plan 的 Constitution Check 直接引用）

| 原则 | 本规格的落实 |
|---|---|
| **I 证据链优先** | FR-016/021/029：每条事件要么三元组齐备，要么显式 `verification-failed`；`uncertain` 为合法结论 |
| **II 免费信号先行** | FR-006 运动门控、FR-007 包级缓冲（不常驻解码帧）、L0 零模型信号先行 |
| **III 通用模型优先** | 边缘仅用判别式模型做**测量与候选**；语义判读走通用 VLM；需先完成 Principle III 修订（见 Dependencies） |
| **IV 双语完备** | FR-054/055：字符串与包词条双语，缺一即回归；SC-017 验收 |
| **V 诚实降级** | FR-019/035/036/037/038/039/047：断流/丢帧/遮挡/模型不可用/磁盘满全部可见，禁止写成"未检出" |
| **VI 对照组与回归** | 本规格要求最小口径 FA/24h 与覆盖声明（SC-021）；完整对照组与影子模式在 `020` |
| **VII 场景包边界** | FR-055：事件名与处置指引来自包词条，MUST NOT 在代码中硬编码领域词 |
| **VIII 凭证纪律** | FR-033 短时令牌；`stream_ref` 不存明文口令；SC-015 零密钥泄露 |
| **IX 不以档位拒绝** | 在线/离线不是"档位"：用户要求"现在看"即走在线链路；缺能力时返回具体缺口，不降级为"无法执行" |

## Clarifications

### Session 2026-10-31

> 以下 4 个口径会影响 `plan.md` 的结构与 `tasks.md` 的排期，**尚未由用户确认**。
> 每条给出"建议默认值"；未确认前，plan 按默认值推进，但必须在 Technical Context 里标 `provisional`。

- **Q1 首发硬件基线是 x86 还是 Orin NX？**
  → A: **待定**。建议：先以 **x86 8 核** 做功能基线（易调试），Orin NX 作为**第二个**验收平台；
  SC-010 的 CPU/内存阈值按两种硬件分别给，不混用。

- **Q2 首发规模是 1 站点 4 路，还是直接 8–16 路？**
  → A: **待定**。建议：**4 路做验收**（可独立演示、复现成本低），**8 路作为上限实测**并如实报数；
  100 路只在容量文档里给测算，不写进 017 的 SC。

- **Q3 值班台形态：桌面 Web 最小，还是必须含大屏与移动只读？**
  → A: **待定**。建议：**桌面 Web 最小 + SSE** 进 017；大屏（多宫格墙）与移动只读放后续规格，
  避免 017 被前端工作量拖垮。

- **Q4 是否必须支持 HLS？**
  → A: **待定**。建议：**SHOULD**（用于接 Caltrans 等公开流做工程验证）；核心能力只保证 RTSP，
  GB28181 走外部网关转 RTSP。

- **Q5 SC 的阈值（首警 p95 ≤5 s、带宽 ≤30 KB/s、4 路/8 路）何时从"建议值"变成"承诺值"？**
  → A: **待定**。建议：先跑 `E1`（4 路 RTSP 端到端压测）与 `E2`（自拍 30 段测 FA/24h），
  用实测回填后，才允许把 SC 用作发布门禁；在此之前一律标 `provisional`。

## Assumptions

- 客户/自建点位可提供 RTSP 地址与只读权限；上行带宽 ≥2 Mbps/盒。
- 边缘设备为 x86（8 核）或 Jetson Orin NX/Nano 级；GPU 可用（TensorRT/ONNX Runtime）。
- 相机时间可由 NTP 对齐；无法对齐时按 FR-004 降级。
- 现有 `perception/`（检测/跟踪/几何）与 `platform/`（多租户/审计/存储/任务）可复用，不需要重写。
- 首批 3 个场景的阈值初始值来自 `00`/`01` 的建议值，需在真实数据上标定（标定属 020）。
- 数据：开发期使用公开研究数据集（UCF-Crime/VIRAT 等，dev set）；验收指标需自有/客户授权数据。

---

## Risks and Mitigations

| 风险 | 影响 | 缓解 |
|---|---|---|
| 公开数据域差大，dev 指标虚高 | 上线即掉 | 只用 dev 数据做"管线通"；验收必须自有数据（020） |
| 夜间/雨雾/逆光性能崩 | 现场不可用 | 明确分级承诺；相机健康检测；必要时补光/热成像（Out of Scope，另行评估） |
| 断流与时钟漂移 | 漏报、跨事件关联错 | FR-002/003/004 + SC-008 强制验证 |
| 误报导致值班员弃用 | 项目废 | 静默期 + 去重 + FA/24h 口径；首批只上"几何可判"场景 |
| Python 边缘性能不足 | 路数上不去 | 先 4 路验证；热路径可下沉 C++/TensorRT；按实测采购，不按 TOPS |
| 许可混入 AGPL | 商用风险 | FR-057 + 许可审计脚本进 CI |
| 客户要求"全自动判定/自动派单" | 责任风险 | FR-056 + A/B/C 能力分档写进验收 |
| 安全联锁被误当能力 | 人身安全/责任 | 明确 Out of Scope，只输出请求信号 |

---

## Dependencies

- **宪法修订**：Principle III 需修订为"通用模型做语义、判别模型做测量"，否则边缘感知与姿态模型的使用与现行条文冲突（见 `00` 附录 E）。
- **数据**：自有/客户授权点位数据（验收）；公开 dev 集（开发）。
- **模型**：RF-DETR/D-FINE/YOLOX（Apache-2.0）、RTMPose（Apache-2.0）、Qwen3-VL 或等价网关（判读）。
- **平台**：现有 `platform/`（鉴权/租户/审计/存储）、`evidence/`（Observation/Claim）、`llm/`（网关与台账）。
- **外部组件**（可选）：MediaMTX/ZLMediaKit（模拟与 GB28181 网关）；不进入产品核心路径。
- **前置**：`018` 的事件 v5 全量字段（本规格只用骨架）、`020` 的评测口径（本规格只用最小口径）。

---

## Out of Scope

- 跨机位身份与轨迹反演（`019`）。
- 17 原语全量、事件 v5 全量字段、场景包 v2 的完整治理（`018`）。
- GT 工具、影子模式、漂移监控、跨场景泛化评测（`020`）。
- 前端 Zone Studio 画布、轨迹沙盘、案卷中心（后续规格）。
- 全城/多站点级联、多协调器。
- GB28181 协议栈自研、WebRTC 低延迟直播集群。
- 人脸/车牌/步态识别、身份断言。
- 安全联锁（GPIO 急停）、产线硬闭锁。
- 音频分析、热成像、PTZ 主动跟踪。
- 任何"预测/预判"承诺。
