import { chromium } from 'playwright-core';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist'] });
const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(7000);
const variants=[['L1',1.5,3.2,1.8,0.4],['L2',1.7,3.0,2.0,0.5],['L3',1.35,3.8,1.6,0.35]];
for(const [name,exp,sun,hemi,amb] of variants){
 await page.evaluate(({exp,sun,hemi,amb})=>{const s=window.__PARIS__.runtime.scene; const e=s.env; s.renderer.toneMappingExposure=exp; if(e.sun)e.sun.intensity=sun; if(e.hemi)e.hemi.intensity=hemi; if(e.ambient)e.ambient.intensity=amb;}, {exp,sun,hemi,amb});
 await page.waitForTimeout(800);
 await page.screenshot({path:`/tmp/light_${name}.png`, timeout:8000});
 console.log('shot',name);
}
await browser.close();
