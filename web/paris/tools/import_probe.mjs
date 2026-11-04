import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page = await browser.newPage();
page.on('console', m => console.log('C', m.text().slice(0,300)));
page.on('pageerror', e => console.log('E', e.message.slice(0,500)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(4000);
const r = await page.evaluate(async () => {
  try { const m = await import('./js/scene.js'); return {ok:true, keys:Object.keys(m)}; }
  catch(e) { return {ok:false, error:String(e && e.stack || e).slice(0,1200)}; }
});
console.log('IMPORT', JSON.stringify(r));
await browser.close();
