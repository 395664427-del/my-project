import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
page.on('console', m => { const t=m.text(); if(t.includes('scene')||t.includes('coverage')||t.includes('相机')) console.log(t.slice(0,400)); });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(6000);
const r=await page.evaluate(()=>{const s=window.__PARIS__?.runtime?.scene;return {fix:s?.getCameraFix?.(), audit:s?.getAudit?.(), metrics:s?.getMetrics?.()?.coverage, stats:s?.getStats?.()};});
console.log(JSON.stringify(r,null,1).slice(0,4000));
await browser.close();
