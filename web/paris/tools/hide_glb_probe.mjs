import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1200,height:800}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(7000);
console.log(JSON.stringify(await page.evaluate(()=>{const s=window.__PARIS__.scene;const root=s?.scene?.getObjectByName?.('paris-glb');const city=s?.city?.group;const children=(city?.children||[]).map(o=>({n:o.name,vis:o.visible,type:o.type}));if(root)root.visible=false;return {root:!!root,city:!!city,cityVis:city?.visible,children:children.slice(0,12),sceneChildren:s.scene.children.map(o=>({n:o.name,vis:o.visible,t:o.type})).slice(0,20)};})));
await page.waitForTimeout(800);
await page.screenshot({path:'/tmp/hide_glb.png',timeout:10000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
