import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(8000);
const r=await page.evaluate(async()=>{const ui=window.__PARIS__.ui; ui.openCamera('cam-03'); await new Promise(r=>setTimeout(r,800)); return {visible:Array.from(document.querySelectorAll('[id*="cam" i],[class*="cam" i]')).filter(e=>e.offsetParent!==null).map(e=>({id:e.id,cls:String(e.className).slice(0,40),w:e.getBoundingClientRect().width,h:e.getBoundingClientRect().height})).filter(x=>x.w>300&&x.h>200).slice(0,5), body:document.body.className};});
console.log(JSON.stringify(r,null,1));
await browser.close();
