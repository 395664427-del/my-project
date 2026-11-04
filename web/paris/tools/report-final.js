/* 最终报告截图：稳定后等 t>=160，直接调用 generateReport + openReport */
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-dev-shm-usage', '--hide-scrollbars'],
  });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const logs = [];
  page.on('pageerror', (e) => logs.push('[pageerror] ' + String(e).slice(0, 200)));
  await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil: 'load', timeout: 90000 });
  await page.waitForFunction(() => window.__PARIS__?.ready === true, { timeout: 90000 }).catch(() => {});
  await page.waitForTimeout(8000);
  const t0 = Date.now();
  let t = 0;
  while (Date.now() - t0 < 330000) {
    t = await page.evaluate(() => window.__PARIS__?.agent?.getState?.().elapsed ?? 0);
    if (t >= 160) break;
    await page.waitForTimeout(2000);
  }
  console.log('t=', t, 'logs=', logs.slice(0, 4));
  const res = await page.evaluate(async () => {
    const r = await window.__PARIS__.runtime.agent.generateReport();
    window.__PARIS__.ui.openReport();
    return { t: window.__PARIS__.agent.getState().elapsed, ev: r?.evidenceCount, htmlLen: (r?.html || '').length };
  });
  await page.waitForTimeout(2600);
  const info = await page.evaluate(() => ({
    drawerHidden: document.querySelector('#reportDrawer')?.hidden,
    range: document.querySelector('#rdRange')?.textContent,
    frameH: document.querySelector('#rdFrame')?.clientHeight,
    srcdocLen: document.querySelector('#rdFrame')?.srcdoc?.length,
    msgs: document.querySelectorAll('#agentList .msg').length,
  }));
  console.log('RES', JSON.stringify(res), 'INFO', JSON.stringify(info));
  await page.screenshot({ path: 'docs/shots/ui-21-1920-report.png' });
  await page.evaluate(() => { try { document.querySelector('#rdFrame').contentWindow.scrollTo(0, 700); } catch (e) {} });
  await page.waitForTimeout(800);
  await page.screenshot({ path: 'docs/shots/ui-22-1920-report-ev.png' });
  await browser.close();
})();
