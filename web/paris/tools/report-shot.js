/* 播放到有证据后，用指令台触发“生成报告”，截图报告抽屉 */
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8899/paris/';
const OUT = process.env.OUT || 'docs/shots';
const TARGET = Number(process.env.TARGET || 165);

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

  const t = () => page.evaluate(() => window.__PARIS__?.agent?.getState?.().elapsed ?? 0);
  const t0 = Date.now();
  while (Date.now() - t0 < 360000) {
    const v = await t();
    if (v >= TARGET) break;
    await page.waitForTimeout(1500);
  }
  console.log('reached t=', await t());
  const before = await page.evaluate(() => ({
    msgs: document.querySelectorAll('#agentList .msg').length,
    ev: (document.querySelector('#evImg')?.src || '').length,
    evidenceCount: window.__PARIS__?.agent?.getState?.().evidence?.length,
  }));
  console.log('before', JSON.stringify(before));

  await page.click('.cmd-chip[data-cmd="生成报告"]', { force: true, timeout: 8000 });
  await page.waitForTimeout(5000);

  const info = await page.evaluate(() => {
    const q = (s) => document.querySelector(s);
    const f = q('#rdFrame');
    return {
      drawerHidden: q('#reportDrawer')?.hidden,
      range: q('#rdRange')?.textContent,
      srcdocLen: (f?.srcdoc || '').length,
      iframeH: f?.clientHeight,
      reportMsgs: document.querySelectorAll('#agentList .msg').length,
      hasReportPayload: !!window.__PARIS__?.ui?.getState?.().reportPayload,
      subtitle: q('#bbSub')?.textContent?.slice(0, 60),
    };
  });
  console.log('INFO', JSON.stringify(info));
  await page.screenshot({ path: `${OUT}/ui-17-1920-report.png` });
  // 滚动 iframe 到中部再截一张（证据区）
  await page.evaluate(() => {
    const f = document.querySelector('#rdFrame');
    try { f.contentWindow.scrollTo(0, 620); } catch (e) {}
  });
  await page.waitForTimeout(700);
  await page.screenshot({ path: `${OUT}/ui-18-1920-report-evidence.png` });
  console.log('LOGS', JSON.stringify(logs.slice(0, 6)));
  await browser.close();
})();
