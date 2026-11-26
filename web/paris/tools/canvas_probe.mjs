import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1200,height:800}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(8000);
console.log(JSON.stringify(await page.evaluate(()=>{const a=document.getElementById('scene-canvas'),b=document.getElementById('scene-fallback');return {realHidden:a.hidden,realDisp:getComputedStyle(a).display,realZ:getComputedStyle(a).zIndex,realSize:[a.width,a.height],fbHidden:b.hidden,fbDisp:getComputedStyle(b).display,fbZ:getComputedStyle(b).zIndex,fbSize:[b.width,b.height],sceneReal:window.__PARIS__.getState().sceneReal};})));
await browser.close();
