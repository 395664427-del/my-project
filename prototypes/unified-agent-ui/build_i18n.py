#!/usr/bin/env python3
"""合并 en.json 与页面/脚本中文串，生成 i18n.js。
- 页面：文本节点 + placeholder + title
- shell.js / interactions.js：纯 UI 字符串字面量（过滤代码片段）
- 词典只保留被使用的键（生产级整洁）；报告缺失键。
用法：python3 build_i18n.py
"""
import json, re, glob
from html.parser import HTMLParser

def norm(s): return re.sub(r'\s+', ' ', s).strip()

class P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0; self.texts = []; self.attrs = []
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'title'): self.skip += 1
        d = dict(attrs)
        for k in ('placeholder', 'title', 'alt'):
            if k in d: self.attrs.append(d[k])
    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'title') and self.skip: self.skip -= 1
    def handle_data(self, data):
        if not self.skip and data.strip(): self.texts.append(data.strip())

cjk = re.compile(r'[一-鿿]')
codeish = re.compile(r'[();{}=+<>]|\bfunction\b|\bvar\b|\breturn\b')
keys = set()
for f in sorted(glob.glob('*.html')):
    p = P(); p.feed(open(f).read())
    for t in p.texts + p.attrs:
        if cjk.search(t): keys.add(norm(t))
# shell.js：结构化提取（NAV 字段 / 标签间文本 / title / alt），避免引号配对错位
src = open('shell.js').read()
for pat in (r'(?:label|tag|group):\s*"([^"]+)"', r'title="([^"]+)"', r'alt="([^"]+)"', r'>([^<>]+)<'):
    for m in re.finditer(pat, src):
        cand = m.group(1)
        if cjk.search(cand) and not codeish.search(cand):
            keys.add(norm(cand))
# shell.js 显式补充：与闭合标签混排、正则难覆盖的纯文案
for extra in ("原型导读", "中文 / EN"):
    keys.add(norm(extra))
# interactions.js：纯 UI 字面量（允许 {n} 模板占位符）
src = open('interactions.js').read()
codeish2 = re.compile(r'[();=<>]|\bfunction\b|\bvar\b|\breturn\b')
for m in re.finditer(r'"([^"\\\n]{1,160})"|\'([^\'\\\n]{1,160})\'', src):
    cand = m.group(1) if m.group(1) is not None else m.group(2)
    if cjk.search(cand) and not codeish2.search(cand):
        keys.add(norm(cand))

en = {norm(k): v for k, v in json.load(open('en.json')).items()}
missing = sorted(k for k in keys if k not in en)
used = {k: v for k, v in en.items() if k in keys}
pruned = len(en) - len(used)
if missing:
    print('MISSING %d:' % len(missing))
    for k in missing: print(' -', k)
else:
    print('missing: 0')
print('used: %d, pruned unused: %d' % (len(used), pruned))

dict_js = json.dumps(used, ensure_ascii=False, separators=(',', ':'))
runtime = '''/* 自动生成：build_i18n.py 合并 en.json + 页面/脚本中文串。改文案请改 en.json 后重跑。 */
(function () {
  "use strict";
  var DICT = %s;
  var LANG = "zh";
  try { LANG = localStorage.getItem("proto-lang") || "zh"; } catch (e) {}
  var reg = [], phReg = [], tiReg = [], elReg = [], alReg = [];
  var titleZh = document.title;
  function norm(s) { return s.replace(/\\s+/g, " ").trim(); }
  function collect() {
    reg = []; phReg = []; tiReg = []; elReg = []; alReg = [];
    var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        var p = n.parentElement;
        if (!p || p.closest("script,style,[data-zh]")) return NodeFilter.FILTER_REJECT;
        return norm(n.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    var n;
    while ((n = walker.nextNode())) {
      var zh = norm(n.nodeValue), en = DICT[zh];
      if (!en) continue;
      reg.push({ node: n, zh: zh, en: en,
        lead: (n.nodeValue.match(/^\\s*/) || [""])[0],
        trail: (n.nodeValue.match(/\\s*$/) || [""])[0] });
    }
    document.querySelectorAll("[data-zh]").forEach(function (el) {
      var zh = norm(el.getAttribute("data-zh"));
      elReg.push({ el: el, zh: zh, en: DICT[zh] || zh });
    });
    document.querySelectorAll("[placeholder]").forEach(function (el) {
      var zh = norm(el.getAttribute("data-ph-zh") || el.getAttribute("placeholder"));
      if (DICT[zh]) phReg.push({ el: el, zh: zh, en: DICT[zh] });
    });
    document.querySelectorAll("[title]").forEach(function (el) {
      var zh = norm(el.getAttribute("title"));
      if (DICT[zh]) tiReg.push({ el: el, zh: zh, en: DICT[zh] });
    });
    document.querySelectorAll("[alt]").forEach(function (el) {
      var zh = norm(el.getAttribute("alt"));
      if (DICT[zh]) alReg.push({ el: el, zh: zh, en: DICT[zh] });
    });
  }
  function apply(lang) {
    var pick = function (r) { return lang === "en" ? r.en : r.zh; };
    reg.forEach(function (r) { r.node.nodeValue = r.lead + pick(r) + r.trail; });
    elReg.forEach(function (r) { r.el.textContent = pick(r); });
    phReg.forEach(function (r) { r.el.setAttribute("placeholder", pick(r)); });
    tiReg.forEach(function (r) { r.el.setAttribute("title", pick(r)); });
    alReg.forEach(function (r) { r.el.setAttribute("alt", pick(r)); });
    var t = DICT[titleZh];
    document.title = (lang === "en" && t) ? t : titleZh;
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
    var btn = document.getElementById("langBtn");
    if (btn) {
      btn.setAttribute("aria-pressed", lang === "en" ? "true" : "false");
      btn.classList.toggle("on", lang === "en");
      if (btn.textContent === "EN" || btn.textContent === "中") btn.textContent = lang === "en" ? "中" : "EN";
    }
  }
  function setLang(lang, instant) {
    LANG = lang;
    try { localStorage.setItem("proto-lang", lang); } catch (e) {}
    if (instant) { apply(lang); return; }
    document.documentElement.classList.add("lang-fade");
    setTimeout(function () { apply(lang); document.documentElement.classList.remove("lang-fade"); }, 140);
  }
  collect(); apply(LANG);
  window.__i18n = {
    lang: function () { return LANG; },
    t: function (zh) { return LANG === "en" ? (DICT[norm(zh)] || zh) : zh; },
    setLang: setLang,
    refresh: function () { collect(); apply(LANG); }
  };
})();
''' % dict_js
open('i18n.js', 'w').write(runtime)
print('i18n.js written')