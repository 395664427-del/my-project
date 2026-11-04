/* ============================================================================
   技能包流程画布（spec 023）
   - 左：Recipe 列表；中：SVG 分层流程图；右：节点属性 + 自然语言改流程
   - 纪律：DAG 分层与合法性由后端算（/api/recipes/<id>/graph），前端只负责画与编辑
   ========================================================================== */
import { t } from "../i18n.js?v=20261028a";
import { Store, getJson, req } from "../api.js?v=20261101a";
import { icon, esc, notice } from "../ui.js";

const NODE_W = 150;
const NODE_H = 58;
const GAP_X = 56;
const GAP_Y = 24;
const PAD = 36;

const USE_LABELS = {
  "signal.free.l0": "全片免费扫描",
  "detector.candidates": "检测候选",
  "vlm.review": "模型复核",
  "cv.measure": "测量",
  "evidence.bind": "证据绑定",
  "report.compose": "生成报告",
  "stats.submit": "提交统计",
  "stats.await": "等待统计",
  "zone.submit": "提交监测",
  "zone.await": "等待监测",
  "vlm.observe": "观察片段",
  "index.locate": "定位片段",
  "investigate.merge": "汇总多视频",
};

function humanLabel(node) {
  if (node.label && node.label !== node.use) return node.label;
  return USE_LABELS[node.use] || node.use;
}

const dict = {
  zh: {
    "flow.title": "流程画布",
    "flow.sub": "技能包的决策流程可以看、可以改，也可以直接用一句话改",
    "flow.list": "技能包流程",
    "flow.empty": "还没有流程",
    "flow.nodes": "节点",
    "flow.edges": "依赖",
    "flow.depth": "层数",
    "flow.overridden": "已自定义",
    "flow.reset": "恢复内置",
    "flow.resetDone": "已恢复内置流程",
    "flow.pick": "先在左侧选一个流程",
    "flow.prop": "节点属性",
    "flow.titleField": "显示标题",
    "flow.when": "执行条件",
    "flow.checkpoint": "需要人工确认",
    "flow.save": "保存修改",
    "flow.saved": "已保存到本租户覆盖",
    "flow.ask": "用一句话改流程",
    "flow.askPh": "例如：把复核拆成两步；删除最后的报告步骤；把这一步改成需要人工确认",
    "flow.askGo": "生成修改方案",
    "flow.preview": "待应用的修改",
    "flow.apply": "应用修改",
    "flow.applied": "已应用",
    "flow.noOps": "没有解析出可应用的修改",
    "flow.failed": "操作失败",
  },
  en: {
    "flow.title": "Flow canvas",
    "flow.sub": "See and edit a skill pack's decision flow, or change it in one sentence",
    "flow.list": "Skill pack flows",
    "flow.empty": "No flows yet",
    "flow.nodes": "Nodes",
    "flow.edges": "Deps",
    "flow.depth": "Layers",
    "flow.overridden": "customised",
    "flow.reset": "Reset to built-in",
    "flow.resetDone": "Built-in flow restored",
    "flow.pick": "Pick a flow on the left",
    "flow.prop": "Node properties",
    "flow.titleField": "Display title",
    "flow.when": "Condition",
    "flow.checkpoint": "Needs human confirmation",
    "flow.save": "Save changes",
    "flow.saved": "Saved to tenant override",
    "flow.ask": "Change the flow in one sentence",
    "flow.askPh": "e.g. split the review step into two; remove the final report step",
    "flow.askGo": "Generate patch",
    "flow.preview": "Pending changes",
    "flow.apply": "Apply",
    "flow.applied": "Applied",
    "flow.noOps": "No applicable change was derived",
    "flow.failed": "Failed",
  },
};

export function view(ctx) {
  const L = () => (Store.lang === "en" ? "en" : "zh");
  const tr = (key) => dict[L()][key] || dict.zh[key] || key;

  const state = { recipes: [], recipeId: "", graph: null, selected: "", ops: [], diff: [], summary: "" };

  ctx.main.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${tr("flow.title")}</h1>
        <p class="sub">${tr("flow.sub")}</p>
      </div>
    </div>
    <div class="flow-shell">
      <aside class="flow-list" id="flowList"></aside>
      <section class="flow-canvas" id="flowCanvas"><div class="flow-empty">${tr("flow.pick")}</div></section>
      <aside class="flow-panel" id="flowPanel"></aside>
    </div>`;

  const listEl = ctx.main.querySelector("#flowList");
  const canvasEl = ctx.main.querySelector("#flowCanvas");
  const panelEl = ctx.main.querySelector("#flowPanel");

  function nodeById(id) {
    return (state.graph?.nodes || []).find((n) => n.id === id) || null;
  }

  function layout(nodes, edges) {
    const byDepth = new Map();
    for (const n of nodes) {
      const d = n.depth || 0;
      if (!byDepth.has(d)) byDepth.set(d, []);
      byDepth.get(d).push(n);
    }
    const depths = [...byDepth.keys()].sort((a, b) => a - b);
    // 层数多时竖排（自上而下），少时横排：横排 6 层会超出画布宽度，竖排刚好铺满。
    const vertical = depths.length >= 4;
    const pos = new Map();
    let width = 0;
    let height = 0;
    const stepMain = (vertical ? NODE_H + GAP_Y + 8 : NODE_W + GAP_X);
    const stepCross = (vertical ? NODE_W + GAP_X : NODE_H + GAP_Y);
    for (const depth of depths) {
      const items = byDepth.get(depth).sort((a, b) => a.id.localeCompare(b.id));
      items.forEach((n, i) => {
        const main = PAD + depths.indexOf(depth) * stepMain;
        const cross = PAD + i * stepCross;
        const x = vertical ? cross : main;
        const y = vertical ? main : cross;
        pos.set(n.id, { x, y });
        width = Math.max(width, x + NODE_W + PAD);
        height = Math.max(height, y + NODE_H + PAD);
      });
    }
    const edgePath = (a, b) => {
      const s = pos.get(a);
      const e = pos.get(b);
      if (!s || !e) return "";
      if (vertical) {
        const x1 = s.x + NODE_W / 2;
        const y1 = s.y + NODE_H;
        const x2 = e.x + NODE_W / 2;
        const y2 = e.y;
        const mid = (y1 + y2) / 2;
        return `M${x1},${y1} C${x1},${mid} ${x2},${mid} ${x2},${y2}`;
      }
      const x1 = s.x + NODE_W;
      const y1 = s.y + NODE_H / 2;
      const x2 = e.x;
      const y2 = e.y + NODE_H / 2;
      const mid = (x1 + x2) / 2;
      return `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`;
    };
    return { pos, vertical, width: Math.max(width, 520), height: Math.max(height, 320), edgePath };
  }

  function renderCanvas() {
    if (!state.graph) {
      canvasEl.innerHTML = `<div class="flow-empty">${tr("flow.pick")}</div>`;
      return;
    }
    const g = state.graph;
    const { pos, width, height, edgePath } = layout(g.nodes, g.edges);
    const edges = g.edges.map((e) => {
      const p = edgePath(e.from, e.to);
      return `<path class="fedge" d="${p}" marker-end="url(#arrow)"></path>`;
    }).join("");
    const nodes = g.nodes.map((n) => {
      const p = pos.get(n.id);
      const sel = state.selected === n.id ? " sel" : "";
      const ck = n.checkpoint ? " checkpoint" : "";
      const sub = [n.use, n.when ? `when: ${n.when}` : "", n.on_failure_label || ""].filter(Boolean).join(" · ");
      const label = humanLabel(n);
      return `<g class="fgroup" data-node="${esc(n.id)}" transform="translate(${p.x},${p.y})"
                 style="cursor:pointer;">
        <rect class="fnode${sel}${ck}" width="${NODE_W}" height="${NODE_H}"></rect>
        <text class="fnode-label" x="12" y="22">${esc(label.slice(0, 14))}</text>
        <text class="fnode-sub" x="12" y="40">${esc(sub.slice(0, 22))}</text>
        ${n.checkpoint ? `<text class="fbadge" x="${NODE_W - 12}" y="16" text-anchor="end">人工确认</text>` : ""}
      </g>`;
    }).join("");
    canvasEl.innerHTML = `
      <div class="flow-canvas-head">
        <span class="title">${esc(g.title?.[L()] || g.recipe_id)}</span>
        <span class="chip">${g.nodes.length} ${tr("flow.nodes")} · ${g.edges.length} ${tr("flow.edges")} · ${g.meta.max_depth + 1} ${tr("flow.depth")}</span>
        ${g.meta.overridden ? `<span class="chip">${tr("flow.overridden")}</span>
          <button class="btn sm" id="flowReset">${esc(tr("flow.reset"))}</button>` : ""}
      </div>
      <svg class="flow-svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
        <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7"
          orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"></path></marker></defs>
        ${edges}${nodes}
      </svg>`;
    canvasEl.querySelectorAll("[data-node]").forEach((el) => {
      el.addEventListener("click", () => {
        state.selected = el.getAttribute("data-node");
        renderCanvas();
        renderPanel();
      });
    });
    const reset = canvasEl.querySelector("#flowReset");
    if (reset) reset.onclick = async () => {
      try {
        await req(`/api/recipes/${encodeURIComponent(g.recipe_id)}/override`, { method: "DELETE" });
        notice(tr("flow.resetDone"), "ok");
        await openRecipe(g.recipe_id);
      } catch (err) { notice(`${tr("flow.failed")}：${err.message}`, "bad"); }
    };
  }

  function renderPanel() {
    const node = nodeById(state.selected);
    panelEl.innerHTML = `
      <div>
        <h4>${tr("flow.prop")}</h4>
        ${node ? `
        <div class="flow-field">
          <label>${tr("flow.titleField")}</label>
          <input type="text" id="fTitle" value="${esc(humanLabel(node))}">
        </div>
        <div class="flow-field">
          <label>${tr("flow.when")}</label>
          <input type="text" id="fWhen" value="${esc(node.when)}" placeholder="leave empty = always">
        </div>
        <label class="flow-hint" style="display:flex;gap:8px;align-items:center;margin-top:8px;">
          <input type="checkbox" id="fCheckpoint" ${node.checkpoint ? "checked" : ""}>
          ${tr("flow.checkpoint")}
        </label>
        <div style="margin-top:10px;"><button class="btn primary sm" id="fSave">${esc(tr("flow.save"))}</button></div>
        ` : `<div class="flow-hint">${tr("flow.pick")}</div>`}
      </div>
      <div style="border-top:1px solid var(--line);padding-top:12px;">
        <h4>${tr("flow.ask")}</h4>
        <div class="flow-field">
          <textarea id="fAsk" placeholder="${esc(tr("flow.askPh"))}"></textarea>
        </div>
        <button class="btn sm" id="fAskGo">${esc(tr("flow.askGo"))}</button>
        <div class="flow-hint" id="fSummary" style="margin-top:8px;">${esc(state.summary || "")}</div>
        <div class="flow-ops" id="fOps"></div>
        ${state.ops.length ? `<button class="btn primary sm" id="fApply">${esc(tr("flow.apply"))}</button>` : ""}
      </div>`;

    const save = panelEl.querySelector("#fSave");
    if (save && node) save.onclick = async () => {
      const label = panelEl.querySelector("#fTitle").value.trim();
      const when = panelEl.querySelector("#fWhen").value.trim();
      const checkpoint = panelEl.querySelector("#fCheckpoint").checked;
      const ops = [];
      if (label && label !== node.label) ops.push({ op: "rename", step_id: node.id, label });
      if (when !== node.when) ops.push({ op: "set", step_id: node.id, field: "when", value: when });
      if (checkpoint !== node.checkpoint) ops.push({ op: "set", step_id: node.id, field: "checkpoint", value: checkpoint });
      if (!ops.length) return;
      try {
        await applyOps(ops);
        notice(tr("flow.saved"), "ok");
      } catch (err) { notice(`${tr("flow.failed")}：${err.message}`, "bad"); }
    };

    panelEl.querySelector("#fAskGo").onclick = async () => {
      const text = panelEl.querySelector("#fAsk").value.trim();
      if (!text) return;
      const btn = panelEl.querySelector("#fAskGo");
      btn.disabled = true;
      try {
        const r = await req(`/api/recipes/${encodeURIComponent(state.recipeId)}/graph/ask`,
          { method: "POST", body: { text } });
        state.ops = r.ops || [];
        state.diff = r.diff || [];
        state.summary = r.summary || "";
        renderPanel();
      } catch (err) {
        notice(`${tr("flow.failed")}：${err.message}`, "bad");
        btn.disabled = false;
      }
    };

    const opsEl = panelEl.querySelector("#fOps");
    opsEl.innerHTML = state.diff.length
      ? state.diff.map((d) => `<div class="flow-op ${esc(d.kind)}">${esc(d.text)}</div>`).join("")
      : (state.ops.length ? `<div class="flow-hint">${tr("flow.noOps")}</div>` : "");

    const apply = panelEl.querySelector("#fApply");
    if (apply) apply.onclick = async () => {
      try {
        await applyOps(state.ops);
        state.ops = []; state.diff = []; state.summary = "";
        notice(tr("flow.applied"), "ok");
      } catch (err) { notice(`${tr("flow.failed")}：${err.message}`, "bad"); }
    };
  }

  async function applyOps(ops) {
    const r = await req(`/api/recipes/${encodeURIComponent(state.recipeId)}/graph/apply`,
      { method: "POST", body: { ops } });
    state.graph = r;
    state.selected = "";
    renderCanvas();
    renderPanel();
    await loadList();
  }

  function renderList() {
    listEl.innerHTML = `<h3>${tr("flow.list")}</h3>` + (state.recipes.length ? state.recipes.map((r) => `
      <div class="flow-item ${r.recipe_id === state.recipeId ? "on" : ""}" data-recipe="${esc(r.recipe_id)}">
        <span class="name">${esc(r.title?.[L()] || r.recipe_id)}</span>
        <span class="meta"><span>${esc(r.pack_id)}</span><span>${r.step_count} 步</span>
          ${r.override === "applied" ? `<span>· ${tr("flow.overridden")}</span>` : ""}</span>
      </div>`).join("") : `<div class="flow-empty">${tr("flow.empty")}</div>`);
    listEl.querySelectorAll("[data-recipe]").forEach((el) => {
      el.onclick = () => openRecipe(el.getAttribute("data-recipe"));
    });
  }

  async function openRecipe(recipeId) {
    state.recipeId = recipeId;
    state.selected = "";
    state.ops = []; state.diff = []; state.summary = "";
    const g = await getJson(`/api/recipes/${encodeURIComponent(recipeId)}/graph`);
    state.graph = g;
    renderCanvas();
    renderPanel();
    renderList();
  }

  async function loadList() {
    const data = await getJson("/api/recipes");
    state.recipes = data.recipes || [];
    renderList();
  }

  (async () => {
    try {
      await loadList();
      if (state.recipes.length) await openRecipe(state.recipes[0].recipe_id);
    } catch (err) {
      canvasEl.innerHTML = `<div class="flow-empty">${tr("flow.failed")}：${esc(err.message)}</div>`;
    }
  })();
}
