# Superpod 图集

> 配套端到端设计：[`../video-agent-superpod-design.md`](../video-agent-superpod-design.md) ·
> 可交互页：[`../video-agent-superpod-architecture.html`](../video-agent-superpod-architecture.html)。

| 文件 | 内容 |
|---|---|
| `flow.mmd` / `.svg` / `.png` | 控制循环：受理 → 规划 → 调度 → 粗扫 → 协调 → 细看/验证 → 合并 → 报告 |
| `planes.mmd` / `.svg` / `.png` | 三平面架构：控制面 / 感知面 / Agent 面 / 证据面 + 基础设施 |
| `tasks.mmd` / `.svg` / `.png` | 任务图：scan[N] → rank → focus[M] → verify[K] → merge → claim → report |
| `satellite.mmd` / `.svg` / `.png` | 卫星/大图：overview → tile → 批量检测 → top-k VLM → 地理合并 |
| `deployment.mmd` / `.svg` / `.png` | MVP 单机 vs 规模化 worker 池 + 批处理 |
| `architecture-full.png` | 交互页默认视图整页截图 |
| `tab-*.png` | 交互页各页签截图 |
| `mermaid-config.json` | Mermaid 渲染配置（字体/配色/曲线） |

## 重新生成

Mermaid CLI 需要 Chrome。macOS 本机可用：

```bash
export PUPPETEER_EXECUTABLE_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
mmdc -i flow.mmd -o flow.svg -c mermaid-config.json -b transparent
mmdc -i flow.mmd -o flow.png -c mermaid-config.json -b white -w 1800
```

把 SVG 内联回交互页（在 `docs/agentic-video-platform/` 下）：

```bash
python3 - <<'PY'
from pathlib import Path
base = Path('.')
tpl = (base / 'video-agent-superpod-architecture.template.html').read_text(encoding='utf-8')
for name in ['flow', 'planes', 'tasks', 'satellite', 'deployment']:
    svg = (base / 'superpod' / f'{name}.svg').read_text(encoding='utf-8')
    tpl = tpl.replace(f'<!--SVG:{name}-->', svg)
(base / 'video-agent-superpod-architecture.html').write_text(tpl, encoding='utf-8')
PY
```

> 没有 ArchiFy CLI 时，Mermaid 源可直接导入支持 Mermaid 的工具；交互页本身零外部依赖，可直接打开。
