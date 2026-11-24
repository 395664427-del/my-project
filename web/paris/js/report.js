/**
 * js/report.js · 可打印 / 可导出的 HTML 复盘报告
 *
 * 契约：
 *   renderReport(state) -> string            // 纯函数，返回完整 HTML 文档字符串
 *   exportReport(state, {mode}) -> object    // 'download' | 'print' | 'html'
 *
 * state 由 agent.js 提供；报告内容全部来自 state.report（agent 在生成时固化快照），
 * 因此报告与现场数字一致，不会因为后来画面变化而改写。
 *
 * 报告结构：事件摘要 → 关键时间线 → 证据链（3–6 张）→ 处置建议矩阵 →
 *           覆盖/盲区评估 → 人员与结果 → 局限声明。
 */

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC[c]);
}

function pad(n) {
  return String(n).padStart(2, '0');
}

function fmtDate(iso) {
  const d = iso ? new Date(iso) : new Date();
  if (Number.isNaN(d.getTime())) return '—';
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function riskClass(level) {
  return level === 'L4' ? 'l4' : level === 'L3' ? 'l3' : level === 'L2' ? 'l2' : 'l1';
}

function riskLabel(level) {
  return { L1: '关注', L2: '注意', L3: '警戒', L4: '紧急' }[level] || '关注';
}

const KIND_LABEL = {
  alert: '告警',
  message: '研判',
  recommendation: '建议',
  prediction: '预测',
  evidence: '证据',
  action: '动作',
  tts: '播报',
  report: '报告',
  replay: '历史回放',
};

function svgPlaceholder(text = '无截图') {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="640" height="360" fill="#EEF1F4"/><g stroke="#C9D1DA" stroke-width="1"><path d="M0 90h640M0 180h640M0 270h640M160 0v360M320 0v360M480 0v360"/></g><text x="320" y="188" font-family="PingFang SC, sans-serif" font-size="18" fill="#8A94A1" text-anchor="middle">${esc(text)}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

function cropStyle(cropBox) {
  const c = cropBox || { x: 0.22, y: 0.2, w: 0.56, h: 0.56 };
  const w = Math.max(0.08, Math.min(1, Number(c.w) || 0.56));
  const h = Math.max(0.08, Math.min(1, Number(c.h) || 0.56));
  const x = Math.max(0, Math.min(1 - w, Number(c.x) || 0));
  const y = Math.max(0, Math.min(1 - h, Number(c.y) || 0));
  return `width:${(100 / w).toFixed(2)}%;left:${(-x / w * 100).toFixed(2)}%;top:${(-y / h * 100).toFixed(2)}%;`;
}

function evidenceCard(ev, idx) {
  const src = ev.dataURL || svgPlaceholder('证据帧未取到');
  return `
  <figure class="ev">
    <div class="ev-img"><img src="${esc(src)}" alt="${esc(ev.title)}"></div>
    <div class="ev-meta">
      <div class="ev-title"><span class="num">${pad(idx + 1)}</span>${esc(ev.title)}</div>
      <div class="ev-sub">${esc(ev.camera || '')} · ${esc(ev.simClock || '')} · 置信度 ${esc(Number(ev.confidence || 0).toFixed(2))}${ev.replay ? ' · 历史节点回放' : ''}</div>
      <div class="ev-sub">${esc(ev.persons != null ? `画面内 ${ev.persons} 人` : '画面内人数未取到')} · ${esc(ev.severity || '')} ${esc(riskLabel(ev.severity))}</div>
    </div>
    <div class="ev-crop" title="局部裁切"><img src="${esc(src)}" alt="裁切" style="${cropStyle(ev.cropBox)}"></div>
  </figure>`;
}

function timelineRows(timeline) {
  const importantActions = new Set(['dispatch', 'barrier', 'lockdown', 'blindspot', 'replay', 'report', 'broadcast', 'press']);
  const rows = (timeline || []).filter((x) => {
    if (!x) return false;
    if (x.kind === 'action') return importantActions.has(x.action);
    return x.kind === 'message' || x.kind === 'alert' || x.kind === 'evidence' || x.kind === 'prediction'
      || x.kind === 'recommendation' || x.kind === 'tts' || x.kind === 'report' || x.kind === 'replay';
  });
  if (!rows.length) return '<tr><td colspan="4" class="muted">无事件</td></tr>';
  return rows.map((r) => {
    const kind = KIND_LABEL[r.kind] || r.kind;
    const sev = r.severity ? `<span class="tag ${riskClass(r.severity)}">${esc(r.severity)}</span>` : '';
    const cam = r.camera || (r.kind === 'action' ? r.action || r.label || '' : '');
    let text = r.text || '';
    if (r.kind === 'action') text = `已执行：${r.label || r.action || ''}${r.status ? `（${r.status}）` : ''}`;
    if (r.kind === 'recommendation') text = `处置建议：${(r.items || []).join('，')}`;
    if (r.kind === 'prediction') text = `人流预测：${(r.exits || []).join('；')}${r.bottleneck ? `｜瓶颈 ${r.bottleneck.label} ${r.bottleneck.density} 人/㎡` : ''}`;
    if (r.kind === 'evidence') text = `证据固化：${r.title || ''}`;
    if (r.kind === 'tts') text = `播报：${r.id || ''}`;
    if (r.kind === 'report') text = `报告生成：${r.id || ''}（证据 ${r.evidence || 0} 张）`;
    return `<tr class="k-${esc(r.kind)}">
      <td class="t">${esc(r.simClock || '')}</td>
      <td class="k">${esc(kind)}${sev}</td>
      <td class="c">${esc(cam)}</td>
      <td class="x">${esc(text)}</td>
    </tr>`;
  }).join('');
}

function recRows(items) {
  if (!items || !items.length) return '<tr><td colspan="7" class="muted">本阶段未生成建议</td></tr>';
  return items.map((r) => `<tr>
    <td class="rt">${esc(r.title)}<div class="muted small">${esc(r.action)}</div></td>
    <td>${esc(r.rationale)}</td>
    <td>${esc(r.risk)}</td>
    <td>${esc(r.sideEffects || '—')}</td>
    <td class="nowrap">${esc(r.eta)}</td>
    <td class="nowrap">${esc(r.owner)}</td>
    <td class="num">${esc(Number(r.confidence || 0).toFixed(2))}</td>
  </tr>`).join('');
}

function recommendationSection(report) {
  const recs = report.recommendations || [];
  const groups = [
    ['immediate', '即时处置（止损 / 防外溢）'],
    ['shortTerm', '短期处置（警力 / 限流 / 取证）'],
    ['midTerm', '中期改进（补盲 / 护栏 / 复盘）'],
  ];
  if (!recs.length) return '<p class="muted">本场未生成处置建议。</p>';
  return groups.map(([key, title]) => {
    const items = recs.filter((r) => r.horizon === key);
    if (!items.length) return '';
    return `<h3 class="sub">${title}</h3>
    <table class="tbl rec">
      <thead><tr><th style="width:15%">处置项</th><th style="width:26%">依据（运行时数字）</th><th style="width:16%">风险</th><th style="width:18%">副作用</th><th>ETA</th><th>责任人</th><th>置信</th></tr></thead>
      <tbody>${recRows(items)}</tbody>
    </table>`;
  }).join('');
}

function blindRows(report) {
  const list = report.coverage?.blindSpots || [];
  if (!list.length) return '<tr><td colspan="4" class="muted">无盲区数据</td></tr>';
  return list.map((b) => `<tr>
    <td class="nowrap"><b>${esc(b.id)}</b></td>
    <td>${esc(b.name)}</td>
    <td>${esc(Math.round(b.area || 0))} ㎡ · ${esc(b.reason || '')}</td>
    <td>${b.covered ? `<span class="tag ok">已补点（${esc(b.action || 'deploy')}）</span>` : '<span class="muted">待补盲</span>'}</td>
  </tr>`).join('');
}

function summaryCells(report) {
  const cells = [
    ['风险峰值', `${esc(report.riskPeak || '—')} ${esc(riskLabel(report.riskPeak))}`],
    ['峰值人数', `${esc(report.personsPeak ?? '—')} 人`],
    ['证据图', `${esc(report.counters?.evidence ?? 0)} 张`],
    ['研判条数', `${esc(report.counters?.messages ?? 0)} 条`],
    ['处置动作', `${esc(report.counters?.actions ?? 0)} 项`],
    ['覆盖 / 盲区', `${esc(report.coverage?.coveredPct ?? '—')}% / ${esc(report.coverage?.blindPct ?? '—')}%`],
    ['伤者 / 带离（推演）', `${esc(report.outcome?.injured ?? 0)} / ${esc(report.outcome?.arrested ?? 0)}`],
    ['剧情时长', `${esc(report.clockStart || '')} – ${esc(report.clockEnd || '')}`],
  ];
  return cells.map(([k, v]) => `<div class="cell"><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`).join('');
}

function segmentRows(report) {
  const segs = report.segments || [];
  if (!segs.length) return '<tr><td colspan="6" class="muted">无分段数据</td></tr>';
  return segs.map((s) => {
    const a = s.actual || {};
    return `<tr>
      <td><b>${esc(s.name)}</b><div class="muted small">${esc(s.clock)} 起</div></td>
      <td class="num">${esc(a.personsPeak ?? '—')}</td>
      <td class="num">${esc(a.densityPeak ?? '—')}</td>
      <td><span class="tag ${riskClass(a.riskPeak || 'L1')}">${esc(a.riskPeak || '—')}</span></td>
      <td class="num">${esc(a.evidence ?? 0)}</td>
      <td class="num">${esc(a.actions ?? 0)}</td>
    </tr>`;
  }).join('');
}

/**
 * 返回完整 HTML 文档字符串（可直接新窗口打开 / 打印 / 下载）。
 * @param {object} state createAgent().getState() 或含 report 的对象
 */
export function renderReport(state = {}) {
  const r = state.report || state;
  if (!r || !r.id) {
    return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>复盘报告 · 未生成</title>
      <style>body{font-family:-apple-system,'PingFang SC',sans-serif;background:#F1F3F5;color:#1A1C1F;padding:40px;}
      .card{background:#fff;border-radius:16px;padding:32px;max-width:880px;margin:0 auto;box-shadow:0 8px 28px rgba(31,45,61,.08);}</style>
      </head><body><div class="card"><h1>复盘报告尚未生成</h1>
      <p>当前推演尚未到达报告节点，或报告生成失败。请先让时间轴运行到「收拢」阶段，或在指令台输入「生成复盘报告」。</p>
      <p class="muted">本页数字全部来自运行时 metrics / detections；未生成时不填充占位数字。</p></div></body></html>`;
  }

  const evidence = (r.evidence || []).slice(0, 6);
  const evHtml = evidence.length
    ? evidence.map((e, i) => evidenceCard(e, i)).join('')
    : '<p class="muted">本场没有固化证据图（未触发高危截图或 capture 不可用）。</p>';

  const keyMoments = r.keyMoments || {};
  const recs = r.recommendations || [];
  const imm = recs.filter((x) => x.horizon === 'immediate');
  const short = recs.filter((x) => x.horizon === 'shortTerm');
  const mid = recs.filter((x) => x.horizon === 'midTerm');

  const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>复盘报告 ${esc(r.id)} · 巴黎共和国广场</title>
<style>
  :root{
    --brand:#0A59F7; --danger:#E84026; --warn:#ED6F21; --ok:#64BB5C;
    --ink:#1A1C1F; --ink2:#4B5563; --muted:#8A94A1; --line:#E3E8ED;
    --bg:#F1F3F5; --card:#FFFFFF;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif;font-size:13px;line-height:1.62;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .page{max-width:1040px;margin:0 auto;padding:28px 20px 60px}
  .sheet{background:var(--card);border-radius:18px;box-shadow:0 10px 34px rgba(31,45,61,.08);overflow:hidden}
  header.hero{padding:26px 30px 20px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:20px;align-items:flex-start}
  .brandline{display:flex;align-items:center;gap:10px;font-size:12px;color:var(--muted);letter-spacing:.04em}
  .brandline img{height:26px;width:auto;display:block}
  .dot{width:8px;height:8px;border-radius:50%;background:var(--brand);box-shadow:0 0 0 4px rgba(10,89,247,.12)}
  h1{margin:10px 0 4px;font-size:24px;letter-spacing:-.01em}
  h1 .sub{font-size:13px;font-weight:400;color:var(--ink2);margin-left:8px}
  .meta{color:var(--muted);font-size:12px}
  .sim{display:inline-flex;align-items:center;gap:6px;background:#FFF4E8;color:#B45309;border:1px solid #F7D7B5;border-radius:999px;padding:4px 10px;font-size:11px;font-weight:600;letter-spacing:.06em;white-space:nowrap}
  .sim b{width:6px;height:6px;border-radius:50%;background:#ED6F21}
  .body{padding:8px 30px 34px}
  h2{font-size:15px;margin:26px 0 12px;display:flex;align-items:center;gap:8px}
  h2:before{content:'';width:4px;height:15px;border-radius:2px;background:var(--brand)}
  h3.sub{font-size:13px;margin:18px 0 8px;color:var(--ink2)}
  .summary{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:6px}
  .cell{background:#F8FAFC;border:1px solid var(--line);border-radius:12px;padding:10px 12px}
  .cell .k{font-size:11px;color:var(--muted)}
  .cell .v{font-size:17px;font-weight:600;margin-top:2px;font-variant-numeric:tabular-nums}
  .cells-wrap{display:grid;gap:10px}
  table.tbl{width:100%;border-collapse:collapse;font-size:12px}
  table.tbl th{text-align:left;color:var(--muted);font-weight:600;border-bottom:1px solid var(--line);padding:7px 8px;background:#FAFBFC}
  table.tbl td{padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
  table.tbl tr:last-child td{border-bottom:none}
  .t{white-space:nowrap;color:var(--ink2);font-variant-numeric:tabular-nums}
  .k{white-space:nowrap}
  .c{white-space:nowrap;color:var(--ink2)}
  .x{color:var(--ink)}
  .nowrap{white-space:nowrap}
  .num{font-variant-numeric:tabular-nums}
  .muted{color:var(--muted)}
  .small{font-size:11px}
  .tag{display:inline-block;padding:1px 6px;border-radius:6px;font-size:10px;font-weight:600;border:1px solid}
  .tag.l1{color:#2F7A46;background:#EFF9F2;border-color:#CDEBD6}
  .tag.l2{color:#9A5B00;background:#FFF7EA;border-color:#F4DEC0}
  .tag.l3{color:#B45309;background:#FFF1E3;border-color:#F5C99E}
  .tag.l4{color:#B42318;background:#FEEDEB;border-color:#F5C2BB}
  .tag.ok{color:#2F7A46;background:#EFF9F2;border-color:#CDEBD6}
  .evidence{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}
  .ev{display:grid;grid-template-columns:1fr 132px;grid-template-rows:auto auto;gap:8px;margin:0;border:1px solid var(--line);border-radius:12px;overflow:hidden;background:#fff;break-inside:avoid}
  .ev-img{grid-column:1;grid-row:1;background:#0F172A;aspect-ratio:16/9;overflow:hidden}
  .ev-img img{width:100%;height:100%;object-fit:cover;display:block}
  .ev-crop{grid-column:2;grid-row:1;align-self:start;aspect-ratio:16/9;height:auto;overflow:hidden;position:relative;background:#0F172A}
  .ev-crop img{position:absolute;height:auto;display:block}
  .ev-meta{grid-column:1/-1;grid-row:2;padding:8px 10px 10px}
  .ev-title{font-weight:600;font-size:12px;display:flex;gap:6px;align-items:baseline}
  .ev-title .num{color:var(--brand)}
  .ev-sub{font-size:11px;color:var(--muted);margin-top:2px}
  .note{background:#F8FAFC;border:1px solid var(--line);border-left:3px solid var(--brand);border-radius:8px;padding:10px 12px;color:var(--ink2);font-size:12px}
  ul.lim{margin:6px 0 0 16px;padding:0;color:var(--ink2)}
  ul.lim li{margin:4px 0}
  .foot{margin-top:26px;padding-top:12px;border-top:1px solid var(--line);display:flex;justify-content:space-between;color:var(--muted);font-size:11px;gap:12px}
  .tools{display:flex;gap:8px;padding:14px 30px;background:#FAFBFC;border-bottom:1px solid var(--line)}
  button{appearance:none;border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:10px;padding:7px 14px;font-size:12px;font-weight:600;cursor:pointer}
  button.primary{background:var(--brand);border-color:var(--brand);color:#fff}
  button:hover{filter:brightness(.97)}
  @media (max-width:760px){.summary{grid-template-columns:1fr 1fr}.evidence{grid-template-columns:1fr}header.hero{flex-direction:column}}
  @media print{
    body{background:#fff;font-size:11px}
    .page{max-width:none;padding:0}
    .sheet{box-shadow:none;border-radius:0}
    .tools{display:none}
    header.hero{padding:0 0 12px}
    .body{padding:0}
    h2{margin:16px 0 8px;break-after:avoid}
    .ev,table.tbl tr,.cell{break-inside:avoid}
    .evidence{grid-template-columns:1fr 1fr;gap:10px}
    @page{size:A4;margin:14mm}
  }
</style>
</head>
<body>
<div class="page">
  <div class="sheet">
    <header class="hero">
      <div>
        <div class="brandline"><img src="../assets/logo.png?v=20261124c" alt="Video Arts">Video Arts · 巴黎 · 公共安全视频推理</div>
        <h1>共和国广场事件复盘<span class="sub">${esc(r.id)}</span></h1>
        <div class="meta">场景：${esc(r.scenario || '集会升级事件模式')}　|　剧情时钟：${esc(r.clockStart)} – ${esc(r.clockEnd)}　|　生成时间：${esc(fmtDate(r.generatedAt))}</div>
      </div>
      <div class="sim"><b></b>SIMULATION · 推演数据</div>
    </header>
    <div class="tools">
      <button class="primary" id="rptPrint">打印 / 导出 PDF</button>
      <button id="rptDownload">下载 HTML</button>
      <button id="rptClose">关闭</button>
    </div>
    <div class="body">
      <h2>事件摘要</h2>
      <div class="summary">${summaryCells(r)}</div>
      <p class="note" style="margin-top:12px">
        本场从「${esc(r.clockStart)}」开始推演，${esc(r.clockEnd)} 收拢。风险峰值 <b>${esc(r.riskPeak || '—')} ${esc(riskLabel(r.riskPeak))}</b>；
        聚集告警 ${esc(keyMoments.gatheredAt || '—')}，冲突 ${esc(keyMoments.clashAt || '—')}，受控 ${esc(keyMoments.controlledAt || '—')}。
        边缘告警领先中心研判 ${esc(keyMoments.edgeLeadSec != null ? `${keyMoments.edgeLeadSec} 秒` : '—')}。
      </p>

      <h2>多镜协作（真实素材）</h2>
      <p class="note">协作链：<b>CAM-02 集结区触发 → CAM-07 纪念碑远焦复核 → CAM-04 疏散口补位 → CAM-03 主通道重捕获</b>。单镜先报局部异常，中心 Agent 请求第二路独立视角；按时间码 + 外观/轨迹 + 空间位置对齐后才升级处置。盲区消失时用相邻镜预置重捕获，证据固化到本报告。</p>
      <p class="muted small">价值：单镜遮挡/误报/断线时，第二路把“看不见”变成“可复核”；四路同源镜头为同一窗口的不同景别，其余素材为相邻/事后镜头。素材来自不同日期/拍摄者，非同一次事件多机位。</p>

      <h2>时间线（关键事件）</h2>
      <table class="tbl">
        <thead><tr><th style="width:72px">时钟</th><th style="width:86px">类型</th><th style="width:96px">镜头</th><th>内容</th></tr></thead>
        <tbody>${timelineRows(r.timeline)}</tbody>
      </table>

      <h2>证据链（${evidence.length} 张）</h2>
      <div class="evidence">${evHtml}</div>
      <p class="muted small" style="margin-top:8px">证据帧来自真实公开素材（或同源公开预览帧），含时间戳/镜头号/检测框/置信度；右上角为局部裁切放大。演示引用，不构成真实监控取证。</p>

      <h2>处置建议</h2>
      ${recommendationSection(r)}
      ${!recs.length ? '<p class="muted">尚未生成建议。</p>' : ''}
      <p class="muted small">即时 ${imm.length} 项 / 短期 ${short.length} 项 / 中期 ${mid.length} 项；每条均为可执行动作，副作用栏为必须同步准备的兜底。</p>

      <h2>覆盖与盲区评估</h2>
      <div class="summary" style="grid-template-columns:repeat(3,1fr)">
        <div class="cell"><div class="k">有效覆盖</div><div class="v">${esc(r.coverage?.coveredPct ?? '—')}%</div></div>
        <div class="cell"><div class="k">重叠覆盖</div><div class="v">${esc(r.coverage?.overlapPct ?? '—')}%</div></div>
        <div class="cell"><div class="k">盲区（补点前 / 后）</div><div class="v">${esc(r.coverage?.blindBefore ?? r.coverage?.blindPct ?? '—')}% / ${esc(r.coverage?.blindAfter ?? r.coverage?.blindPct ?? '—')}%</div></div>
      </div>
      <table class="tbl" style="margin-top:12px">
        <thead><tr><th style="width:64px">编号</th><th style="width:150px">位置</th><th>原因 / 面积</th><th style="width:130px">补盲状态</th></tr></thead>
        <tbody>${blindRows(r)}</tbody>
      </table>

      <h2>分段复盘（实际 vs 期望区间）</h2>
      <table class="tbl">
        <thead><tr><th>阶段</th><th>峰值人数</th><th>峰值密度</th><th>风险峰值</th><th>证据</th><th>动作</th></tr></thead>
        <tbody>${segmentRows(r)}</tbody>
      </table>

      <h2>人员与处置结果</h2>
      <div class="summary" style="grid-template-columns:repeat(4,1fr)">
        <div class="cell"><div class="k">伤者（推演）</div><div class="v">${esc(r.outcome?.injured ?? 0)} 人</div></div>
        <div class="cell"><div class="k">带离</div><div class="v">${esc(r.outcome?.arrested ?? 0)} 人</div></div>
        <div class="cell"><div class="k">地铁限流</div><div class="v">${r.flags?.metroLockdown ? '已实施' : '未实施'}</div></div>
        <div class="cell"><div class="k">广播 / 路障</div><div class="v">${esc(r.flags?.broadcast ?? 0)} 次 / ${esc((r.barriers || []).length)} 处</div></div>
      </div>
      <table class="tbl" style="margin-top:12px">
        <thead><tr><th>警力单位</th><th>状态</th><th>方向</th><th>剩余 ETA</th></tr></thead>
        <tbody>${(r.units || []).map((u) => `<tr><td><b>${esc(u.id)}</b> ${esc(u.name || '')}</td><td>${esc(u.status === 'onsite' ? '已到位' : '调动中')}</td><td>${esc(u.target || '—')}</td><td class="num">${esc(u.status === 'onsite' ? '0 分' : `${u.etaMin} 分`)}</td></tr>`).join('') || '<tr><td colspan="4" class="muted">无调度记录</td></tr>'}</tbody>
      </table>

      <h2>局限声明</h2>
      <ul class="lim">${(r.limitations || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul>

      <div class="foot">
        <span>${esc(r.id)} · ${esc(r.generatedBy || 'agent-story')}</span>
        <span>所有数字来自运行时 metrics / detections；本文件为推演复盘，不是真实监控记录。</span>
      </div>
    </div>
  </div>
</div>

</body>
</html>`;

  return html;
}

/**
 * 触发下载 / 打印。无 document 环境（Node 测试）时只返回 html，不报错。
 * @param {object} state
 * @param {{mode?:'download'|'print'|'html', filename?:string}} opts
 */
export function exportReport(state = {}, opts = {}) {
  const html = renderReport(state);
  const mode = opts.mode || 'download';
  const id = (state.report?.id || 'report').replace(/[^A-Za-z0-9_-]/g, '');
  const filename = opts.filename || `Republique-report-${id}.html`;
  if (typeof document === 'undefined' || typeof window === 'undefined') {
    return { ok: false, mode, html, filename, reason: 'no-document' };
  }
  if (mode === 'html') return { ok: true, mode, html, filename };
  if (mode === 'print') {
    const w = window.open('', '_blank');
    if (!w) return { ok: false, mode, html, filename, reason: 'popup-blocked' };
    w.document.open();
    w.document.write(html);
    w.document.close();
    setTimeout(() => { try { w.focus(); w.print(); } catch (e) { console.warn(e); } }, 350);
    return { ok: true, mode, filename };
  }
  try {
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    return { ok: true, mode: 'download', url, filename };
  } catch (err) {
    return { ok: false, mode: 'download', html, filename, reason: String(err && err.message || err) };
  }
}

export default { renderReport, exportReport };
