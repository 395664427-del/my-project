import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
const logs=[];page.on('console',m=>{if(m.text().includes('GLB')||m.text().includes('load'))logs.push(m.text().slice(0,180));});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(10000);
console.log(JSON.stringify(await page.evaluate(()=>{const s=window.__PARIS__.scene;const root=s?.scene?.getObjectByName?.('paris-glb');return {glbSize:window.__glbSize,using:s?.getStats?.().usingGlb,root:!!root,children:root?.children?.length,meshes:(()=>{let n=0,mats=[];root?.traverse?.(o=>{if(o.isMesh){n++;if(o.material&&mats.length<6)mats.push({n:o.material.name,map:!!o.material.map,color:o.material.color?.getHexString?.()});}});return {n,mats};})()};}),null,1).slice(0,1500));
console.log(logs.slice(-8));
await browser.close();
