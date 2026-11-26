/* 按故事时间推进并抓多张验收截图（真实浏览器） */
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8899/paris/';
const OUT = process.env.OUT || 'docs/shots';

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-dev-shm-usage', '--hide-scrollbars'],
  });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const logs = [];
  page.on('pageerror', (e) => logs.push('[pageerror] ' + String(e).slice(0, 200)));
  page.on('console', (m) => { if (m.type() === 'error') logs.push('[err] ' + m.text().slice(0, 160)); });
  await page.goto(BASE + '?intro=0&modal=0', { waitUntil: 'load', timeout: 60000 });

  const state = () => page.evaluate(() => {
    const a = window.__PARIS__?.agent; const st = a?.getState?.() || {};
    return {
      t: st.elapsed ?? 0, clock: st.simClock, msgs: document.querySelectorAll('#agentList .msg').length,
      recos: document.querySelectorAll('#recoList .reco').length,
      ev: (document.querySelector('#evImg')?.src || '').length,
      risk: st.risk?.level, seg: st.segmentId,
      audit: [document.querySelector('#auditCover')?.textContent, document.querySelector('#auditOverlap')?.textContent, document.querySelector('#auditBlind')?.textContent],
      est: !document.querySelector('#auditEst')?.hidden,
      degraded: !document.querySelector('#vpDegraded')?.hidden,
      overlays: [...document.querySelectorAll('.cam-ov')].filter((n) => !n.classList.contains('is-hidden')).length,
      sceneReal: window.__PARIS__?.getState?.().sceneReal,
    };
  });
  const waitT = async (target, maxMs = 400000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < maxMs) {
      const s = await state();
      if (s.t >= target) return s;
      await page.waitForTimeout(1000);
    }
    return state();
  };
  const shot = async (name) => {
    const s = await state();
    console.log('SHOT', name, JSON.stringify(s));
    await page.screenshot({ path: `${OUT}/${name}.png` });
    return s;
  };

  await waitT(4);
  await waitT(40);
  await shot('ui-05-1920-baseline');
  await waitT(158);
  await shot('ui-06-1920-tension');
  await waitT(238);
  await shot('ui-07-1920-clash');

  // 相机主监看
  try {
    await page.click('.cam-ov[data-cam="cam-03"] .cam-card', { timeout: 4000 });
    await page.waitForTimeout(1500);
    await shot('ui-08-1920-camera');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(500);
  } catch (e) { logs.push('[cam-modal] ' + e.message.slice(0, 120)); }

  // 证据放大
  try {
    await page.click('#evThumb', { timeout: 4000 });
    await page.waitForTimeout(900);
    await shot('ui-09-1920-evidence');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
  } catch (e) { logs.push('[ev-modal] ' + e.message.slice(0, 120)); }

  // 指令台：点快捷 chip
  try {
    await page.click('.cmd-chip[data-cmd="预测 10 分钟人流"]', { timeout: 3000 });
    await page.waitForTimeout(2200);
    await shot('ui-10-1920-command');
  } catch (e) { logs.push('[cmd] ' + e.message.slice(0, 120)); }

  // presenter
  try {
    await page.keyboard.press('p');
    await page.waitForTimeout(600);
    await shot('ui-11-1920-presenter');
  } catch (e) { logs.push('[presenter] ' + e.message.slice(0, 120)); }

  console.log('LOGS', JSON.stringify(logs.slice(0, 10)));
  await browser.close();
})();
