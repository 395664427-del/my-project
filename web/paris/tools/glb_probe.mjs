import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
page.on('console', m => console.log('CONSOLE', m.text().slice(0,300)));
page.on('pageerror', e => console.log('PAGEERROR', e.message.slice(0,300)));
page.on('response', r => { if (r.url().includes('.glb')) console.log('RESP', r.status(), r.url()); });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(12000);
const r = await page.evaluate(async () => {
  const s=window.__PARIS__?.runtime?.scene;
  let f=null, fe=null;
  try { const res=await fetch('./assets/model/paris_fallback.glb',{method:'HEAD'}); f={ok:res.ok,status:res.status,type:res.headers.get('content-type'),len:res.headers.get('content-length')}; } catch(e){ fe=String(e); }
  return { usingGlb: s?.getStats?.().usingGlb, stats:s?.getStats?.(), glbRoot: !!s?.glbRoot, fetch:f, fetchErr:fe, errors: window.__PARIS__?.errors };
});
console.log(JSON.stringify(r,null,1));
await browser.close();
