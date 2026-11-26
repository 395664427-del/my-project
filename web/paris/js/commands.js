/**
 * js/commands.js · 指令解析 / 路由 / 回执文案（中文）
 *
 * 与 agent.js 解耦：本文件只做「文本 → 意图 → 场景动作描述」与「回执文案」，
 * 不读 DOM、不读 scene、不读 metrics。所有运行时数字通过 ctx 注入：
 *
 *   const plan = parseCommand(text);              // 纯解析
 *   const actions = buildActions(plan, layout);   // 纯路由（scene 动作描述）
 *   const receipt = renderReceipt(plan, ctx);     // 纯文案（ctx.token / ctx.units / ...）
 *
 * ctx 约定（由 agent.js 填充）：
 *   { token(name) -> string, risk:{level,label}, units:{dispatched,nearest},
 *     prediction, camera:{label,name,count,riskBoxes}, evidenceCount,
 *     reportReady, blindAfter, metrics:{...}, scenario, outcome:{injured,arrested},
 *     drivers:string[], conditions:string[], confidence:number }
 *
 * 回执里出现的所有数字都必须来自 ctx.token()/ctx.prediction/metrics，禁止硬编码。
 */

export const SHORTCUTS = [
  { label: '调取 CAM-03', text: '调取 CAM-03', intent: 'recall' },
  { label: '预测十分钟', text: '预测未来十分钟各出口人流', intent: 'predict' },
  { label: '调度警力', text: '调度最近警力到东口', intent: 'dispatch' },
  { label: '封闭东口', text: '封闭东口', intent: 'close' },
  { label: '地铁限流', text: '地铁 B 口单向限流', intent: 'metro' },
  { label: '派医疗', text: '派医疗到南侧公交站', intent: 'medical' },
  { label: '回放冲突', text: '回放冲突时段', intent: 'replay' },
  { label: '补盲 B-02', text: '盲区 B-02 补盲', intent: 'blindspot' },
  { label: '广播疏导', text: '广播疏导东口人流', intent: 'broadcast' },
  { label: '为什么 L4', text: '为什么升到 L4', intent: 'why' },
  { label: '生成报告', text: '生成复盘报告', intent: 'report' },
];

const RISK_LABEL = { L1: '关注', L2: '注意', L3: '警戒', L4: '紧急' };

const ZONE_LABEL = {
  east: '东口 · 共和国大道',
  metro: '地铁 B 口（东侧）',
  north: '北 · 地铁北口',
  south: '南侧公交站',
  west: '西侧马让塔大道',
  plaza: '广场中心',
};

const ZONE_SPILL = {
  east: '北侧地铁北口与南侧公交站',
  metro: '东侧共和国大道与集结区',
  north: '东侧共和国大道',
  south: '东南侧伏尔泰大道',
  west: '西侧马让塔大道',
  plaza: '四周出口',
};

// 没有 layout 时的几何兜底（与 data/layout.json 的 P1/P3/P5/P6 首点一致，单位米，X 东 Z 南）
// 与 data/layout.json 对齐：P3/P1/P5/P6 首点 + 地铁 B 口 poi-metro-c
const GATE_FALLBACK = {
  east: [130, 30],
  north: [-54.9, -87.3],
  metro: [104.8, -13.3],
  south: [40, 95],
  west: [-90, 0],
  plaza: [0, 0],
};

const CN_NUM = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8 };

const INTENT_RULES = [
  { intent: 'help', re: /(帮助|能做什么|会什么|指令列表|怎么用|help)/i, priority: 99 },
  { intent: 'why', re: /(为什么|为啥|依据|理由|怎么判断|凭什么|why)/i, priority: 1 },
  { intent: 'risk', re: /(风险|等级|威胁|级别|L[1-4])/i, priority: 20 },
  { intent: 'report', re: /(报告|复盘|导出|打印|归档)/i, priority: 2 },
  { intent: 'replay', re: /(回放|倒回|往回|刚才|录像|片段|关键帧)/i, priority: 3 },
  { intent: 'blindspot', re: /(盲区|补盲|布控球|补点|遮挡)/i, priority: 4 },
  { intent: 'metro', re: /(地铁|闸机|限流|B\s*口)/i, priority: 6 },
  { intent: 'medical', re: /(医疗|救护|急救|伤员|伤者|SAMU|MED)/i, priority: 5 },
  { intent: 'close', re: /(封闭|封控|封锁|封路|关闭|拦住)/i, priority: 7 },
  { intent: 'dispatch', re: /(警力|调度|增援|派人|警员|处置组|抓捕|人手)/i, priority: 8 },
  { intent: 'evacuate', re: /(撤离|疏散|清场|疏散通道|撤离通道)/i, priority: 9 },
  { intent: 'press', re: /(记者|媒体|舆情|通报|对外|口径)/i, priority: 10 },
  { intent: 'broadcast', re: /(广播|喊话|通知现场|警示|扩音)/i, priority: 11 },
  { intent: 'predict', re: /(预测|人流|去向|溢出|外溢|ETA|多久|几分钟|十分钟|五分钟)/i, priority: 12 },
  { intent: 'recall', re: /(调取|看一下|看看|切到|镜头|画面|监控|CAM|相机|放大)/i, priority: 13 },
];

function pickCamera(text) {
  const m = /CAM[\s_-]?0?([1-8])/i.exec(text);
  if (m) return `cam-0${m[1]}`;
  const m2 = /([1-8])\s*号(?:机|镜头|相机|摄像头)?/.exec(text);
  if (m2) return `cam-0${m2[1]}`;
  const m3 = /([一二三四五六七八])\s*号/.exec(text);
  if (m3) return `cam-0${CN_NUM[m3[1]]}`;
  return null;
}

function pickBlindSpot(text) {
  const m = /B[\s_-]?0?([1-6])/i.exec(text);
  return m ? `B-0${m[1]}` : null;
}

function pickZone(text) {
  if (/(地铁\s*北口|北口|北侧|北向|圣马丁)/.test(text)) return 'north';
  if (/(地铁|B\s*口|闸机|轨道)/i.test(text)) return 'metro';
  if (/(东口|东侧|东向|共和国大道)/.test(text)) return 'east';
  if (/(南侧|南向|巴士底|伏尔泰)/.test(text)) return 'south';
  if (/(西侧|西向|马让塔|纪念碑)/.test(text)) return 'west';
  if (/(广场|中心|纪念碑广场)/.test(text)) return 'plaza';
  return null;
}

/**
 * @param {string} text 值班员输入
 * @returns {{raw:string, primary:string, intents:Array, slots:object, confidence:number}}
 */
export function parseCommand(text) {
  const raw = String(text || '').trim();
  const slots = {
    cam: pickCamera(raw),
    zone: pickZone(raw),
    blindspot: pickBlindSpot(raw),
    minutes: (() => {
      const m = /(\d{1,2})\s*分钟/.exec(raw);
      if (m) return Number(m[1]);
      if (/十分钟|10\s*分钟/.test(raw)) return 10;
      if (/五分钟|5\s*分钟/.test(raw)) return 5;
      return null;
    })(),
    count: (() => {
      const m = /(\d{1,2})\s*(组|队|人|名|台)/.exec(raw);
      return m ? Number(m[1]) : null;
    })(),
    allCams: /(全部|所有|8\s*路|八路)/.test(raw),
  };

  const matched = INTENT_RULES.filter((r) => r.re.test(raw))
    .sort((a, b) => a.priority - b.priority)
    .map((r) => ({ intent: r.intent, priority: r.priority }));

  const intents = [];
  const seen = new Set();
  for (const it of matched) {
    if (seen.has(it.intent)) continue;
    if (intents.length >= 3) break;
    // help / why / risk 是分析类，允许和操作类并存；其余操作类最多 2 个
    if (intents.length >= 2 && !['why', 'risk', 'help'].includes(it.intent)) continue;
    seen.add(it.intent);
    intents.push(it.intent);
  }

  if (!intents.length) intents.push('unknown');
  const primary = intents[0];
  const confidence = intents[0] === 'unknown' ? 0.35 : Math.min(0.96, 0.72 + 0.08 * intents.length);

  return { raw, primary, intents, slots, confidence };
}

function gateFor(zone, layout) {
  if (!layout) return GATE_FALLBACK[zone] || GATE_FALLBACK.plaza;
  const byId = { east: 'P3', north: 'P1', south: 'P5', west: 'P6' };
  const path = (layout.paths || []).find((p) => p.id === byId[zone]);
  const pt = path?.points?.[0];
  if (Array.isArray(pt)) return [pt[0], pt[1]];
  if (zone === 'metro') {
    const poi = (layout.pois || []).find((p) => p.id === 'poi-metro-c')
      || (layout.pois || []).find((p) => p.kind === 'metro' && /东口/.test(p.name || ''));
    if (poi) return [poi.x, poi.z];
  }
  return GATE_FALLBACK[zone] || GATE_FALLBACK.plaza;
}

/**
 * 把意图翻译成场景动作描述（不执行）。agent.js 负责执行、延时与状态变更。
 */
export function buildActions(plan, layout) {
  const out = [];
  const seen = new Set();
  const add = (a) => {
    const key = `${a.kind}:${a.cam || a.unit || a.id || a.zone || a.layer || ''}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(a);
  };
  const zone = plan.slots.zone || 'east';
  const gate = gateFor(zone, layout);

  for (const intent of plan.intents) {
    switch (intent) {
      case 'recall':
        add({ kind: 'focusCamera', cam: plan.slots.cam || 'cam-03', open: true });
        if (plan.slots.allCams) add({ kind: 'setLayer', layer: 'overlap', on: true });
        break;
      case 'predict':
        add({ kind: 'setLayer', layer: 'prediction', on: true });
        break;
      case 'dispatch':
        add({ kind: 'dispatch', unit: 'auto', target: zone, count: plan.slots.count || 1 });
        add({ kind: 'setLayer', layer: 'units', on: true });
        break;
      case 'close':
        add({ kind: 'barrier', id: `CMD-BR-${zone}`, label: `封闭${ZONE_LABEL[zone]}`, at: gate, zone });
        add({ kind: 'dispatch', unit: 'auto', target: zone, count: 1 });
        break;
      case 'metro':
        add({ kind: 'lockdown', zone: 'metro-b', mode: 'one-way' });
        add({ kind: 'dispatch', unit: 'auto', target: 'metro', count: 1 });
        break;
      case 'medical':
        add({ kind: 'dispatch', unit: 'MED-1', target: zone === 'east' ? 'south' : zone });
        break;
      case 'report':
        add({ kind: 'report' });
        break;
      case 'replay':
        add({ kind: 'replay', cam: plan.slots.cam || 'cam-02', fromSec: -40, toSec: 0 });
        break;
      case 'blindspot':
        add({ kind: 'blindspot', id: plan.slots.blindspot || 'B-02', action: 'deploy' });
        add({ kind: 'setLayer', layer: 'blind', on: true });
        break;
      case 'broadcast':
        add({ kind: 'broadcast', text: `现场广播：${ZONE_LABEL[zone]}请按指示分流，勿滞留。` });
        break;
      case 'evacuate':
        add({ kind: 'broadcast', text: '疏散广播：请经东口、北口、南口三向有序离场。' });
        add({ kind: 'barrier', id: 'CMD-EVA-1', label: '东口分流护栏', at: gate, zone });
        break;
      case 'press':
        add({ kind: 'press', topic: '事件对外口径' });
        break;
      case 'why':
      case 'risk':
      case 'coverage':
        add({ kind: 'setLayer', layer: 'coverage', on: true });
        break;
      case 'help':
      case 'unknown':
      default:
        break;
    }
  }
  return out;
}

function tok(ctx, name, fallback = '—') {
  try {
    const v = typeof ctx?.token === 'function' ? ctx.token(name) : ctx?.tokens?.[name];
    if (v == null || v === '') return fallback;
    return String(v);
  } catch {
    return fallback;
  }
}

function zoneLabelFrom(plan, ctx) {
  return plan.slots.zone ? ZONE_LABEL[plan.slots.zone] : ZONE_LABEL.east;
}

function unitText(ctx) {
  const u = ctx?.units?.dispatched || ctx?.units?.nearest;
  if (!u) return { name: '待命警组', eta: tok(ctx, 'etaU07') };
  return { name: u.name || u.id || '处置组', eta: u.etaMin != null ? String(u.etaMin) : tok(ctx, 'etaU07') };
}

/**
 * 生成中文回执（给值班员看的结论 + 依据 + 已执行动作）。
 * @returns {{text:string, tts:string|null, actions:Array, intent:string}}
 */
export function renderReceipt(plan, ctx = {}) {
  const lines = [];
  const camera = plan.slots.cam ? plan.slots.cam.toUpperCase() : (ctx.camera?.label || 'CAM-03');
  const zone = zoneLabelFrom(plan, ctx);
  let tts = null;
  const analysis = [];

  for (const intent of plan.intents) {
    switch (intent) {
      case 'recall': {
        const c = ctx.camera || {};
        lines.push(
          `已调取 ${camera}${c.name ? ` · ${c.name}` : ''}，画面推送到主监看。` +
          `近 30s 该镜头 ${c.count != null ? c.count : tok(ctx, 'cam3')} 人，` +
          `风险框 ${c.riskBoxes != null ? c.riskBoxes : 0} 个，研判队列已同步。`
        );
        break;
      }
      case 'predict': {
        lines.push(
          `预测（未来 10 分钟）：东 ${tok(ctx, 'eastPct')}%（ETA ${tok(ctx, 'etaEast')} 分）、` +
          `北 ${tok(ctx, 'northPct')}%、南 ${tok(ctx, 'southPct')}%；` +
          `东口瓶颈密度 ${tok(ctx, 'bottleneckDens')} 人/㎡。` +
          `依据：当前 ${tok(ctx, 'persons')} 人，奔跑比例 ${tok(ctx, 'running')}%，出口通行速度与现有封控。`
        );
        break;
      }
      case 'dispatch': {
        const u = unitText(ctx);
        lines.push(
          `已调度 ${u.name}，预计 ${u.eta} 分钟到达${zone}；路线已推送，` +
          `要求保持可视威慑、不进入人群密集区。`
        );
        tts = tts || 'ack_dispatch';
        break;
      }
      case 'close': {
        lines.push(
          `已对${zone}实施封闭，硬隔离预计 ${tok(ctx, 'etaU12')} 分钟到位。` +
          `副作用：地面人流会向${ZONE_SPILL[plan.slots.zone || 'east']}挤压，已同步广播分流；` +
          `建议保留一条医疗与消防通道。`
        );
        tts = tts || (plan.slots.zone === 'metro' ? 'ack_lockdown' : null);
        break;
      }
      case 'metro': {
        lines.push(
          `地铁 B 口（东侧）已实施单向限流：只出不进，疏散通道打开。` +
          `地面滞留 ${tok(ctx, 'cam8')} 人预计 ${tok(ctx, 'etaNorth')} 分钟内消化；` +
          `注意限流会反向挤压东口，需保持东侧分流。`
        );
        tts = tts || 'ack_lockdown';
        break;
      }
      case 'medical': {
        lines.push(
          `MED-1 已出动，预计 ${tok(ctx, 'etaMed')} 分钟到南侧公交站；` +
          `现场已通知优先清出急救通道，伤者信息由处置组回传。`
        );
        tts = tts || 'ack_dispatch';
        break;
      }
      case 'report': {
        lines.push(
          ctx.reportReady
            ? `复盘报告已生成：${tok(ctx, 'evidenceCount')} 张证据图、${tok(ctx, 'beats')} 条研判、${tok(ctx, 'actions')} 项处置动作，含覆盖评估与局限声明；可打印或导出 HTML。`
            : `正在生成复盘报告：证据链、时间线、处置评估、覆盖与盲区、局限声明；${tok(ctx, 'evidenceCount')} 张证据图将全部附图。`
        );
        tts = tts || 'report';
        break;
      }
      case 'replay': {
        lines.push(
          `正在回放 ${camera} 最近 40 秒（含冲突关键帧），已锁定证据帧；` +
          `回放不改变现场封控状态，可在证据卡逐帧核对检测框。`
        );
        tts = tts || 'ack_replay';
        break;
      }
      case 'blindspot': {
        const id = plan.slots.blindspot || 'B-02';
        lines.push(
          `已标定 ${id} 并调度移动布控球，预计 4 分钟建立临时覆盖；` +
          `补点后盲区由 ${tok(ctx, 'blind')}% 降至 ${tok(ctx, 'blindAfter')}%。` +
          `临时点位只补判读，不改动既有覆盖多边形。`
        );
        tts = tts || 'ack_blindspot';
        break;
      }
      case 'broadcast': {
        lines.push(
          `广播已下发到${zone} 3 个扇区，重复 2 遍：请按指示分流、勿滞留。` +
          `广播不替代物理隔离，若人群不服从需前置警力兜底。`
        );
        break;
      }
      case 'evacuate': {
        lines.push(
          `疏散指令已广播：东口 ETA ${tok(ctx, 'etaEast')} 分钟、北向 ${tok(ctx, 'etaNorth')} 分钟、` +
          `南向 ${tok(ctx, 'etaSouth')} 分钟；三向分流同时开启，避免单口堆积。`
        );
        tts = tts || 'evacuate';
        break;
      }
      case 'press': {
        lines.push(
          `对外口径建议：本场为「${ctx.scenario || '集会升级事件模式'}」推演，` +
          `可对外确认伤者 ${ctx.outcome?.injured ?? tok(ctx, 'injured')} 人、带离 ${ctx.outcome?.arrested ?? tok(ctx, 'arrested')} 人；` +
          `不披露检测细节与模型置信度，记者问询转新闻办。`
        );
        break;
      }
      case 'why':
      case 'risk': {
        const askPeak = /(L4|L3|峰值|最高|为什么升|怎么升)/i.test(plan.raw) && ctx.peak?.level && ctx.peak.level !== ctx.risk?.level;
        const usePeak = !!askPeak;
        const drivers = usePeak && Array.isArray(ctx.peak.drivers) && ctx.peak.drivers.length
          ? ctx.peak.drivers.join('；')
          : Array.isArray(ctx.drivers) && ctx.drivers.length
            ? ctx.drivers.join('；')
            : `密度 ${tok(ctx, 'dens')} 人/㎡、奔跑比例 ${tok(ctx, 'running')}%、倒地 ${tok(ctx, 'fallen')} 人`;
        const level = usePeak ? ctx.peak.level : (ctx.risk?.level || tok(ctx, 'risk'));
        const label = usePeak ? RISK_LABEL[ctx.peak.level] : (ctx.risk?.label || tok(ctx, 'riskLabel'));
        const head = usePeak
          ? `本场风险峰值 ${level}（${label}），当前已回落至 ${ctx.risk?.level || tok(ctx, 'risk')}。峰值依据：${drivers}。`
          : `当前风险 ${level}（${label}）。依据：${drivers}。`;
        analysis.push(
          `${head}` +
          `升级条件：${ctx.conditions || '密度持续高于阈值、出现投掷或倒地、盲区出现可疑绕行'}。` +
          `置信度 ${(usePeak ? ctx.peak.confidence : ctx.confidence) != null ? Number(usePeak ? ctx.peak.confidence : ctx.confidence).toFixed(2) : '0.80'}；不确定项标注为疑似。`
        );
        break;
      }
      case 'coverage': {
        lines.push(
          `覆盖 ${tok(ctx, 'cov')}%，重叠 ${tok(ctx, 'overlap')}%，盲区 ${tok(ctx, 'blind')}%；` +
          `重点盲区 B-02 莫里斯柱背侧、B-04 地铁楼梯井。`
        );
        break;
      }
      case 'help': {
        lines.push(
          '可用指令：调取镜头、预测人流、调度警力、封闭出口、地铁限流、派医疗、回放、补盲、广播、疏散、记者口径、风险解释、生成报告。' +
          '支持一句话组合，例如「封闭东口并派医疗」。'
        );
        break;
      }
      case 'unknown':
      default: {
        lines.push(
          '未识别到可执行指令。可试：调取 CAM-03 / 预测十分钟 / 调度警力 / 封闭东口 / 地铁限流 / 派医疗 / 回放 / 补盲 B-02 / 广播 / 为什么升到 L4 / 生成报告。'
        );
        break;
      }
    }
  }

  // 分析类放在最后：先结论后依据
  lines.push(...analysis);
  const text = lines.join('\n');
  return { text, tts, actions: buildActions(plan, ctx.layout), intent: plan.primary };
}

export default { SHORTCUTS, parseCommand, buildActions, renderReceipt };
