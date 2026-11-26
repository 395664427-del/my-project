import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1200,height:800}});
const bad=[];page.on('response',r=>{if(r.status()>=400)bad.push([r.status(),r.url()]);});
await page.goto('http://127.0.0.1:18898/web/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000}); await page.waitForTimeout(5000);
console.log(bad.slice(-20));
await browser.close();
