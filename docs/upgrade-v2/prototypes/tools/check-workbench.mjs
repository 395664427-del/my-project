#!/usr/bin/env node
/**
 * 040 电影场景真实产物 · 无浏览器校验（可重复运行）
 *
 * 为什么要有这个脚本：本机没有浏览器，不能靠"看起来正常"。这里做三件事：
 * 1. 抽出页面里的 `<script>` 块做 `new Function` 语法校验，并确认 `</html>` 正常结尾；
 * 2. 用最小 DOM 桩在 vm 里执行电影 UI 脚本，注入真实 `data/film-qczg.json`，
 *    断言行数（50 条/页）、幕段数（9）、关系图节点（20）与边（154）；
 * 3. 单独测"数据缺失"分支：payload=null 时必须回退 DEMO FIXTURE 并显示提示，
 *    不得渲染空白。
 *
 * 用法：
 *   node docs/upgrade-v2/prototypes/tools/check-workbench.mjs
 *   （加 --verbose 打印每个断言）
 */

import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');            // prototypes/
const HTML = path.join(ROOT, 'agentic-video-workbench.html');
const PAYLOAD = path.join(ROOT, 'data', 'film-qczg.json');
const VERBOSE = process.argv.includes('--verbose');

let failed = 0;
function check(name, cond, detail = '') {
  if (cond) {
    if (VERBOSE) console.log(`  ✓ ${name}${detail ? ' · ' + detail : ''}`);
  } else {
    failed += 1;
    console.log(`  ✗ ${name}${detail ? ' · ' + detail : ''}`);
  }
}

/* ---------------- 1. 静态检查 ---------------- */
const html = fs.readFileSync(HTML, 'utf8');
const blocks = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
console.log(`[static] script blocks = ${blocks.length}`);
blocks.forEach((code, i) => {
  try {
    new Function(code);
    check(`script#${i + 1} 语法`, true, `${code.length} chars`);
  } catch (err) {
    check(`script#${i + 1} 语法`, false, String(err && err.message));
  }
});
check('文件以 </html> 结尾', /<\/html>\s*$/.test(html));
check('无外链脚本', !/<script[^>]+src=/i.test(html));
check('无 CDN 样式表', !/<link[^>]+href=["']https?:/i.test(html));
check('包含真实产物面板', html.includes('id="filmRealPanel"'));
check('包含 DEMO FIXTURE 徽标（其余场景不变）', html.includes('id="fixPill"'));
check('不再通过 iframe 打开真实场景表',
  !html.includes("iframe src=\"film-index.html\""));

/* ---------------- 2. 最小 DOM 桩 ---------------- */
function makeClassList() {
  const set = new Set();
  return {
    add: (...names) => names.forEach((n) => set.add(n)),
    remove: (...names) => names.forEach((n) => set.delete(n)),
    toggle: (name, force) => {
      const want = force === undefined ? !set.has(name) : !!force;
      if (want) set.add(name); else set.delete(name);
      return want;
    },
    contains: (name) => set.has(name),
    _set: set
  };
}
function makeElement(selector) {
  return {
    __selector: selector,
    classList: makeClassList(),
    style: {},
    dataset: {},
    innerHTML: '',
    textContent: '',
    title: '',
    disabled: false,
    addEventListener() {},
    removeEventListener() {},
    querySelector: () => null,
    closest: () => null,
    getAttribute: () => null,
    setAttribute() {},
    appendChild() {}
  };
}

const registry = new Map();
const getEl = (selector) => {
  if (!registry.has(selector)) registry.set(selector, makeElement(selector));
  return registry.get(selector);
};
const documentStub = {
  querySelector: (selector) => getEl(selector),
  querySelectorAll: () => [],
  createElement: (tag) => makeElement('<' + tag + '>'),
  body: makeElement('body'),
  documentElement: makeElement('html'),
  addEventListener() {}
};
const windowStub = {
  __FILM_CHECK_NO_FETCH__: true,
  addEventListener() {},
  removeEventListener() {},
  location: { search: '' }
};
const context = {
  window: windowStub,
  document: documentStub,
  console,
  setTimeout,
  clearTimeout,
  fetch: () => Promise.reject(new Error('no network in check')),
  S: { scene: 'film' },          // block 1 的全局状态（这里只给电影场景）
  URLSearchParams,
};
context.globalThis = context;
vm.createContext(context);

/* 执行最后一块（电影 UI）脚本；前面的块依赖大量真实 DOM，不在校验范围内 */
const filmScript = blocks[blocks.length - 1];
vm.runInContext(filmScript, context, { filename: 'film-ui.js' });
const ui = vm.runInContext('window.__FILM_UI__', context);
check('导出 __FILM_UI__', !!ui && typeof ui.setData === 'function');

/* ---------------- 3. 真实产物断言 ---------------- */
const payload = JSON.parse(fs.readFileSync(PAYLOAD, 'utf8'));
console.log(`[data] ${path.basename(PAYLOAD)} · 场景 ${payload.scenes.length} / 角色 ${payload.characters.length} / 幕 ${payload.acts.length} / 关系 ${payload.relations.length}`);

ui.setData(payload);
check('setData 接受真实产物', ui.state().hasData === true);

const firstPage = ui.buildSceneRows(payload, { limit: 50 });
check('场景列表首页 = 50 条', firstPage.length === 50, `实际 ${firstPage.length}`);
check('场景总数 = 483', payload.scenes.length === 483);
check('第二页 = 100 条', ui.buildSceneRows(payload, { limit: 100 }).length === 100);
const row = firstPage[0];
check('行字段齐全（时间/地点/动作/角色数/卡片状态）',
  typeof row.time === 'string' && 'place_zh' in row && 'action_full' in row &&
  typeof row.characters === 'number' && typeof row.card_status === 'string');
check('动作摘要不超过 60 字', Array.from(row.action_short).length <= 60);

const acts = ui.layoutActs(payload);
check('幕时间轴 = 9 段', acts.length === 9, `实际 ${acts.length}`);
check('幕标题已内联', acts.every((a) => typeof a.title === 'string' && a.title.length > 0));
const widthSum = acts.reduce((sum, a) => sum + a.widthPct, 0);
check('幕宽度按比例（合计≈100%）', Math.abs(widthSum - 100) < 1.5, `合计 ${widthSum.toFixed(1)}%`);
const actsSorted = payload.acts.slice().sort((a, b) => a.t_start - b.t_start);
const firstAct = actsSorted[0];
const actScenes = ui.scenesForAct(payload, firstAct);
const expectedByActId = payload.scenes.filter((s) => s.act_id === firstAct.act_id).length;
check('按幕过滤（scenes[].act_id 口径）', actScenes.length === expectedByActId && expectedByActId > 0,
  `第1幕 ${actScenes.length} 条 / act_id 口径 ${expectedByActId} 条`);
check('幕内 scene_ids 与 act_id 口径一致',
  firstAct.scene_ids.length === expectedByActId,
  `scene_ids ${firstAct.scene_ids.length} / act_id ${expectedByActId}`);
const actIdSet = new Set(payload.acts.map((a) => a.act_id));
const sceneActIds = [...new Set(payload.scenes.map((s) => s.act_id))];
check('全部 scene.act_id 都能在 acts[].act_id 里找到',
  sceneActIds.every((id) => actIdSet.has(id)),
  `${sceneActIds.length} 个不同 act_id`);

const graph = ui.graphLayout(payload);
check('关系图节点 = 20', graph.nodes.length === 20, `实际 ${graph.nodes.length}`);
check('关系图边 = 154', graph.edges.length === 154, `实际 ${graph.edges.length}`);
check('三类边齐全', new Set(graph.edges.map((e) => e.rel_type)).size === 3,
  [...new Set(graph.edges.map((e) => e.rel_type))].join(','));
check('边宽随权重映射', graph.edges.every((e) => e.width > 0));

/* DOM 渲染计数（读 innerHTML） */
check('DOM 场景行 = 50', (getEl('#frScenes').innerHTML.match(/data-scene="/g) || []).length === 50);
check('DOM 幕段 = 9', (getEl('#frActs').innerHTML.match(/data-fr-act="/g) || []).length === 9);
check('DOM 图边 line = 154', (getEl('#frGraph').innerHTML.match(/<line /g) || []).length === 154);
check('DOM 图节点 = 20', (getEl('#frGraph').innerHTML.match(/class="fr-node"/g) || []).length === 20);
check('真实产物徽标', getEl('#fixPill').textContent.includes('真实'),
  getEl('#fixPill').textContent);
check('面板可见', !getEl('#filmRealPanel').classList.contains('hide'));
const rendered = ['#frScenes', '#frActs', '#frGraph', '#frMeta']
  .map((sel) => getEl(sel).innerHTML).join('');
check('渲染结果无 undefined 字样', !/undefined/.test(rendered));
check('场景行带可追溯 tooltip', getEl('#frScenes').innerHTML.includes('film-qczg.json'));
check('页面含三类边图例与免责声明',
  html.includes('CO_OCCURS 同场景') && html.includes('SAME_SHOT 同镜头') &&
  html.includes('ADJACENT 相邻场景') && html.includes('不做身份认定'));
check('未加载提示隐藏', getEl('#frFallback').classList.contains('hide'));

/* ---------------- 4. 数据缺失分支 ---------------- */
ui.setData(null);
console.log('[fallback] setData(null)');
check('hasData=false', ui.state().hasData === false);
check('回退 DEMO FIXTURE 徽标', getEl('#fixPill').textContent === 'DEMO FIXTURE',
  getEl('#fixPill').textContent);
check('显示"真实产物未加载"', !getEl('#frFallback').classList.contains('hide') &&
  getEl('#frFallback').textContent.includes('真实产物未加载'));
check('正文区域隐藏（不渲染空白）', getEl('#frBody').classList.contains('hide'));
check('旧场景行已清空（不留上一次渲染的影子）', getEl('#frScenes').innerHTML === '');
check('旧关系图已清空', getEl('#frGraph').innerHTML === '');

/* 非电影场景：面板必须隐藏，且不碰徽标 */
context.S.scene = 'other';
ui.render();
check('非电影场景面板隐藏', getEl('#filmRealPanel').classList.contains('hide'));

console.log('');
if (failed) {
  console.log(`[FAIL] ${failed} 项断言失败`);
  process.exit(1);
}
console.log('[OK] 全部断言通过（语法 / 50 行分页 / 9 幕 / 20 节点 / 154 边 / 缺失回退）');
