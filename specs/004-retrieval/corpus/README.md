# 检索语料库：登记、获取与合规

**Feature**: 004-retrieval | **Updated**: 2026-10-22

本目录只放**清单**，不放视频、图片、缩略图、embedding 或任何可还原媒体的内容。
媒体统一落在 `PANOPTES_CORPUS_ROOT`（默认 `var/corpus/`，已被 `.gitignore` 覆盖）或外部对象存储。

> 公开素材无法覆盖人物/服装/宗教等场景时，按 [ai-video-brief.md](ai-video-brief.md) 生成受控语料；
> 其中 §13 是交通/人流监控批量场景（T01–T08、C01–C08）和 MiniMax H3 / Colab 方案。
> AI 视频同样只落本地，仓库只提交 manifest/QA 清单。

---

## 1. 硬规则

| # | 规则 | 原因 |
|---|---|---|
| R1 | 视频/图片/缩略图/embedding **不得**进入 Git、Git LFS、镜像或发布包 | 用户明确要求；仓库体积与许可风险 |
| R2 | 仓库只提交 `sources.yaml`、`clips.yaml`（后续）、`local.example.yaml`、校验和与许可元数据 | 可复现、可审计，不含内容 |
| R3 | 新增语料**不得**使用 LFS；现有 5 段种子是历史 LFS 资产，保留不动 | 避免仓库/流量膨胀 |
| R4 | 公开源只登记 URL/许可/访问方式；需要注册、签协议、申请表的，**人工**获取 | 不绕过访问控制 |
| R5 | `license_status=unclear` 或 `redistribution!=allowed` 的片段**只允许内网评测** | 法务与再分发风险 |
| R6 | 人脸/车牌不做识别；`pii=true` 的片段默认不进演示库 | 隐私与产品红线 |
| R7 | 对外演示/截图/报告附录只用 `license_status=verified && redistribution=allowed && demo_allowed=true` 的片段 | 可对外举证 |
| R8 | 每个片段必须有 `sha256`；缺失时测试 skip，不得用空文件/占位视频 | 评测可信度 |

---

## 2. 目录布局

```text
specs/004-retrieval/corpus/
├── sources.yaml                  # 源登记（本文件旁）
├── clips.yaml                    # 片段登记（获取后生成；只含元数据）
├── local.example.yaml            # 本机路径映射模板（不含真实主目录）
├── corpus-manifest.schema.json   # sources/clips 的 JSON Schema
└── README.md

${PANOPTES_CORPUS_ROOT:-var/corpus}/
├── media/{source_id}/{clip_id}.mp4
├── frames/{source_id}/{clip_id}/
├── queries/                      # 检索查询图/视频
├── annotations/
└── local.yaml                    # 本机 overlay，gitignored
```

`local.yaml` 只在本机存在，把逻辑源 ID 映射到绝对路径；仓库中永远不出现 `/Users/...`。

---

## 3. 新增一个源

1. 在 `sources.yaml` 的 `sources` 下追加条目；字段见 `corpus-manifest.schema.json`。
2. 确认 `access`、`license`、`license_status`、`redistribution`、`commercial_use`、`pii`。
   不确定就填 `unclear`/`unknown`，不要猜 `allowed`。
3. 记录规模、标注类型、机位、适用事件、已知偏差（摆拍/合成/单场景）。
4. 运行校验：

```bash
python - <<'PY'
import json, yaml
from jsonschema import validate
schema = json.load(open("specs/004-retrieval/corpus/corpus-manifest.schema.json"))
data = yaml.safe_load(open("specs/004-retrieval/corpus/sources.yaml"))
validate(data, schema)
print("sources.yaml OK")
PY
```

5. 获取后生成 `clips.yaml`：每个片段一行，含 `sha256`、时长、分辨率、fps、机位、场景、昼夜、许可快照、`pii`、`demo_allowed`。
6. 不要提交媒体；不要跑 `git add -A`。

---

## 4. 获取流程（人工/显式）

| 访问类型 | 做法 |
|---|---|
| `open` + `redistribution=allowed` | 可写一次性脚本下载到 `var/corpus/media/`；必须校验 sha256、记录来源与许可；脚本不进 CI |
| `open` + `redistribution=unknown/prohibited` | 人工下载到本机/内网存储；只登记，不分发 |
| `registration` / `agreement` | 由负责人注册/签协议；记录账号/协议编号（不含凭证） |
| `request` | 走官方申请表；记录批准邮件编号 |
| `internal` | 客户/合作方提供；签 DPA；只放授权环境 |

**禁止**：
- 在 CI、Docker build、测试 setup 中自动下载数据集；
- 把数据集 URL 当作公开 CDN 直接喂给在线服务；
- 把媒体转成 base64 提交进仓库或 issue；
- 用爬虫绕过登录/付费墙。

---

## 5. 本地素材映射

复制模板：

```bash
cp specs/004-retrieval/corpus/local.example.yaml var/corpus/local.yaml
# 编辑 var/corpus/local.yaml，填入本机路径
export PANOPTES_CORPUS_ROOT="$PWD/var/corpus"
```

`local.yaml` 示例：

```yaml
version: 1
sources:
  local_aivideotest_seed:
    root: /path/to/AIVIDEOTEST/videos
  local_traffic_library:
    root: /path/to/09_视频素材/交通事故
  local_lta:
    root: /path/to/09_视频素材/LTA/LTA视频样例-2608
  local_idn_rail_station:
    root: /path/to/09_视频素材/印尼国铁AI视频集/05_火车站AI安全监控与视频分析
```

`local.yaml` 在 `var/` 下，已被 gitignore；不要把真实路径写进 `sources.yaml` 或提交。

---

## 6. 领域与深度

`sources.yaml` 的 `quotas` 是规划值。v1 目标：

- 6 领域、≥120 段独立片段、每段 ≥60 s（医疗跌倒可 20 s）；
- 每领域至少 2 种机位、至少 1 个夜间/低照度、至少 1 个硬负样本；
- 长视频 ≥5 min：MEVA/XD-Violence；
- 多摄像头：MEVA/VIRAT/AI City；
- 遮挡/鱼眼：SFMP、ShanghaiTech；
- 真实医院/社区监控不公开：用 URFD/MCFD/VFP290K 作代理，并在报告中写明「模拟/代理数据」，不得宣称真实医院召回。

### 6.1 为什么没有「一键下载全部」

- 许可状态不一，自动下载会混合可再分发与不可再分发的数据；
- 大部分源需要注册/协议/申请；
- 用户明确要求不下载视频内容到仓库；
- 语料需要人工筛选与事件标注，自动下载只解决「有文件」，不解决「可评测」。

---

## 7. 事件与检索标注

每个片段至少需要：

```yaml
clip_id: sfmp_carriage_001
source_id: sfmp_metro_fisheye
sha256: "..."
duration_s: 180.0
camera_mode: fisheye
scene_type: metro_carriage
day_night: day
events:
  - type: crowding
    t_start: 42.0
    t_end: 66.0
    severity: medium
    note: "站台拥挤，乘客密度骤增"
retrieval_queries:
  - id: q_zh_metro_crowd_001
    modality: text
    lang: zh
    text: "地铁站台人群突然拥挤"
    targets: [clip, event]
    relevant: [{t_start: 42.0, t_end: 66.0, grade: 2}]
```

- 事件级 GT 用 `t_start/t_end`；时刻检索的 `grade=2` 要求误差 ≤3 s。
- 检索查询与事件 GT 分开：事件 GT 用于 001/006；查询集用于 `retrieval_v1`。
- 中英查询成对（同义），用于跨语言 Δ。

---

## 8. 许可与演示白名单

- `license_status=verified` 需要能指向具体许可证文本/URL；口头许可不算。
- `redistribution=allowed` 才允许把片段放进对外演示环境；`demo_allowed` 还要满足 `pii=false` 或已完成脱敏。
- CC BY / CC BY-NC-SA 需署名；NC 素材不得用于商业演示。
- 许可快照写入 `clips.yaml`（字段 `license_snapshot`），源站条款变更不追溯已获取片段，但新增片段必须重新核对。
- 本清单不是法律意见；有疑问走法务。

---

## 9. 隐私与安全

- 不运行人脸识别、车牌 OCR 身份检索；`attributes.plate_hash` 只用于同一车辆的去重/精确匹配，不做身份关联。
- `pii=true` 片段：访问受租户/角色限制；缩略图签名；演示前脱敏。
- 真实医院/社区数据必须有 DPA、最小必要、保留期限、删除流程。
- 日志不记录原图/原视频；查询审计只存哈希。
- 泄露/误传媒体按安全事故处理（参考宪法 VIII）。

---

## 10. 与现有 `eval/` 的关系

- `eval/seed/gt_v2.yaml`、`gt_v3.yaml`、`eval/videos/*.mp4` 是 001/006/008 的历史评测资产，走 LFS；本计划不迁移、不复制。
- 新增的 `retrieval_v1` 语料独立登记，使用外部存储 + manifest；不要把新视频放进 `eval/videos/`。
- 若未来要把种子视频移出 LFS，需单独提案（会影响 001/006/008 的复现），不在 004 范围。

---

## 11. 最小验收

- `sources.yaml` 通过 JSON Schema；
- 每个非 `internal` 源有 `verified_at` 与可访问 URL；
- 每个 `clips.yaml` 条目有 `sha256`，且 `git check-ignore` 确认媒体路径被忽略；
- `retrieval_v1` 的查询覆盖矩阵：文/图/视频 × 帧/事件/报告 × zh/en × 6 领域；
- 外演白名单为空或全部满足 R7。
