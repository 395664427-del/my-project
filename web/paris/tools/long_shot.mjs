import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(28000);
console.log(JSON.stringify(await page.evaluate(()=>{const s=window.__PARIS__.scene;const root=s?.scene?.getObjectByName?.('paris-glb');let im=[];root?.traverse?.(o=>{if(o.isMesh&&o.material&&o.material.map&&im.length<3)im.push({map:!!o.material.map,imgType:o.material.map.image?.constructor?.name,w:o.material.map.image?.width,version:o.material.map.version,needs:o.material.map.needsUpdate});});return {using:s?.getStats?.().usingGlb,glbSize:window.__glbSize,im};}),null,1));
await page.screenshot({path:'/tmp/long_view.png',timeout:10000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
