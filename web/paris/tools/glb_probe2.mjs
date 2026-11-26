import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
page.on('console', m => { const t=m.text(); if(t.includes('scene')||t.includes('GLB')||t.includes('error')||t.includes('Error')) console.log('CONSOLE', t.slice(0,300)); });
page.on('pageerror', e => console.log('PAGEERROR', e.message.slice(0,300)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil:'load', timeout:30000 });
for (const ms of [5000,10000,20000,30000]) { await page.waitForTimeout(ms===5000?5000:ms-(ms===10000?5000:ms===20000?10000:20000)); const s=await page.evaluate(()=>window.__PARIS__?.runtime?.scene?.getStats?.()); console.log('T',ms,JSON.stringify({usingGlb:s?.usingGlb, fps:s?.fps})); }
const manual = await page.evaluate(async () => {
  try {
    const mod = await import('./vendor/addons/loaders/GLTFLoader.js');
    const loader = new mod.GLTFLoader();
    const g = await new Promise((res,rej)=>loader.load('./assets/model/paris_fallback.glb', res, undefined, rej));
    const box = new (await import('./vendor/three.module.js')).Box3().setFromObject(g.scene);
    return {ok:true, children:g.scene.children.length, size: box.getSize(new (await import('./vendor/three.module.js')).Vector3()).toArray()};
  } catch(e) { return {ok:false, error:String(e && e.stack || e).slice(0,500)}; }
});
console.log('MANUAL', JSON.stringify(manual));
await browser.close();
