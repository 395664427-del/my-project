import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1200,height:800}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(10000);
console.log(JSON.stringify(await page.evaluate(()=>{const s=window.__PARIS__.scene;const root=s?.scene?.getObjectByName?.('paris-glb');return {using:s?.getStats?.().usingGlb,glbSize:window.__glbSize,rootVis:root?.visible,rootParent:root?.parent?.name,cityVis:s?.city?.group?.visible,cityParent:s?.city?.group?.parent?.name,children:root?.children?.length};})));
await browser.close();
