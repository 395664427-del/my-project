import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
for (const u of ['http://127.0.0.1:8899/paris/?intro=0&modal=0','http://127.0.0.1:18898/web/paris/?intro=0&modal=0']) {
 const page=await browser.newPage({viewport:{width:1600,height:950}});
 await page.goto(u,{waitUntil:'load',timeout:30000}); await page.waitForTimeout(9000);
 console.log(u, JSON.stringify(await page.evaluate(()=>{const s=window.__PARIS__.scene;return {dpr:devicePixelRatio,pr:s?.renderer?.getPixelRatio?.(),stats:s?.getStats?.(),canvas:[s?.renderer?.domElement?.width,s?.renderer?.domElement?.height]};})));
 await page.close();
}
await browser.close();
