import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
const logs=[];page.on('console',m=>{if(m.text().includes('GLB')||m.text().includes('scene'))logs.push(m.text().slice(0,160));});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(11000);
console.log(JSON.stringify(await page.evaluate(()=>{const s=window.__PARIS__.scene;const root=s?.scene?.getObjectByName?.('paris-glb');let imgs=[];root?.traverse?.(o=>{if(o.isMesh&&o.material&&o.material.map&&imgs.length<5)imgs.push({img:!!o.material.map.image,comp:!!o.material.map.image?.complete,w:o.material.map.image?.naturalWidth,color:o.material.color?.getHexString?.()});});return {using:s?.getStats?.().usingGlb,glbSize:window.__glbSize,root:!!root,rootVis:root?.visible,cityVis:s?.city?.group?.visible,imgs,stats:s?.getStats?.()};}),null,1).slice(0,2200));
console.log('LOGS',logs.slice(-8));
await browser.close();
