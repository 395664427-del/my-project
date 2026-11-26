/* Paris demo QA shot: real browser, real time, optional interaction script.
   usage: NODE_PATH=$(npm root -g) node tools/qa-shot.js <url> <out.png> [waitMs] [--click=selector] [--eval=js]
*/
const { chromium } = require('playwright');

(async () => {
  const [url, out, waitArg] = process.argv.slice(2);
  const waitMs = Number(waitArg || 12000);
  const clicks = process.argv.filter((a) => a.startsWith('--click=')).map((a) => a.slice(8));
  const evals = process.argv.filter((a) => a.startsWith('--eval=')).map((a) => a.slice(7));

  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args: [
      '--use-gl=angle',
      '--use-angle=swiftshader',
      '--enable-unsafe-swiftshader',
      '--disable-dev-shm-usage',
      '--hide-scrollbars',
      '--force-device-scale-factor=1',
    ],
  });
  const page = await browser.newPage({ viewport: { width: Number(process.env.W || 1920), height: Number(process.env.H || 1080) }, deviceScaleFactor: 1 });
  const logs = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') logs.push(`[${m.type()}] ${m.text()}`.slice(0, 300)); });
  page.on('pageerror', (e) => logs.push('[pageerror] ' + String(e).slice(0, 400)));
  await page.goto(url, { waitUntil: 'load', timeout: 60000 });
  await page.waitForTimeout(Math.min(3000, waitMs));
  if (process.argv.includes('--startagent')) {
    await page.evaluate(() => { try { window.__PARIS__?.agent?.start?.(); } catch (e) { window.__startErr = String(e); } });
  }
  const probe1 = await page.evaluate(() => {
    const a = window.__PARIS__?.agent; const st = a?.getState?.();
    return { hasTick: typeof a?.tick, playing: st?.playing, t: st?.elapsed, msgs: document.querySelectorAll('#agentList .msg').length };
  });
  await page.waitForTimeout(Math.max(0, waitMs - 3000));
  const probe2 = await page.evaluate(() => {
    const a = window.__PARIS__?.agent; const st = a?.getState?.();
    return { playing: st?.playing, t: st?.elapsed, clock: st?.simClock, msgs: document.querySelectorAll('#agentList .msg').length, startErr: window.__startErr || null, docHidden: document.hidden };
  });
  console.log('PROBE', JSON.stringify({ probe1, probe2 }));
  for (const sel of clicks) {
    try { await page.click(sel, { timeout: 3000 }); await page.waitForTimeout(700); }
    catch (e) { logs.push('[click-fail] ' + sel + ' ' + e.message.slice(0, 120)); }
  }
  const info = await page.evaluate(() => {
    const q = (s) => document.querySelector(s);
    const feed = q('#feed-cam-03');
    const imgs = [...document.querySelectorAll('.cam-ov .cam-preview canvas')];
    return {
      bodyState: document.body.dataset.paris || null,
      ready: !!window.__PARIS__?.ready,
      hasParis: !!window.__PARIS__,
      state: window.__PARIS__?.getState?.() || null,
      agentMsgs: document.querySelectorAll('#agentList .msg').length,
      recos: document.querySelectorAll('#recoList .reco').length,
      evImg: (q('#evImg')?.src || '').length,
      evKind: q('#evKind')?.textContent,
      evCam: q('#evCam')?.textContent,
      recTitle: q('.reco .reco-act')?.textContent,
      threat: q('#threatLv')?.textContent,
      clock: q('#clock')?.textContent,
      audit: [q('#auditCover')?.textContent, q('#auditOverlap')?.textContent, q('#auditBlind')?.textContent],
      auditEst: !q('#auditEst')?.hidden,
      degraded: !q('#vpDegraded')?.hidden,
      degradedText: q('#vpDegradedText')?.textContent,
      sceneCanvasHidden: q('#scene-canvas')?.hidden,
      feedCanvas: feed ? [feed.width, feed.height, feed.clientWidth, feed.clientHeight] : null,
      feedCanvases: document.querySelectorAll('#feedRow canvas').length,
      overlayCanvases: imgs.length,
      overlaysShown: [...document.querySelectorAll('.cam-ov')].filter((n) => !n.classList.contains('is-hidden')).length,
      subtitle: q('#bbSub')?.textContent?.slice(0, 90),
      stage: q('#bbStage')?.textContent,
      railScroll: [q('#rail')?.scrollHeight, q('#rail')?.clientHeight],
      fps: q('#legendMeta')?.textContent,
    };
  });
  console.log(JSON.stringify({ info, logs: logs.slice(0, 12) }, null, 2));
  await page.screenshot({ path: out });
  await browser.close();
})();
