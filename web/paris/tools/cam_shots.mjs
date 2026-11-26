import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil:'load', timeout:30000 });
await page.waitForTimeout(8000);
const cams = [
  ['A',[300,270,300],[50,0,0]],
  ['B',[272,172,300],[48,2,0]],
  ['C',[230,120,300],[50,4,0]],
  ['D',[200,95,260],[52,6,0]],
];
for (const [name,pos,target] of cams) {
  await page.evaluate(({pos,target})=>{ const s=window.__PARIS__.runtime.scene; s.camera.position.set(...pos); s.controls.target.set(...target); s.controls.update(); s.camera.lookAt(target[0],target[1],target[2]); }, {pos,target});
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `/tmp/cam_${name}.png` });
  console.log('shot',name);
}
await browser.close();
