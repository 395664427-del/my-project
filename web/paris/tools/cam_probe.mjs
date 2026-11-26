import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(7000);
const r = await page.evaluate(() => {
  const s = window.__PARIS__?.runtime?.scene;
  const c = s?.camera, t = s?.controls?.target;
  const rect = document.querySelector('#scene-canvas')?.getBoundingClientRect();
  return { cam: c ? c.position.toArray().map(v=>+v.toFixed(1)) : null, target: t ? t.toArray().map(v=>+v.toFixed(1)) : null, fov: c?.fov, aspect: c?.aspect, rect: rect ? {w:Math.round(rect.width),h:Math.round(rect.height),x:Math.round(rect.x),y:Math.round(rect.y)} : null, usingGlb: s?.getStats?.().usingGlb, stats: s?.getStats?.() };
});
console.log(JSON.stringify(r,null,1));
await page.screenshot({ path:'/tmp/main_probe.png' });
await browser.close();
