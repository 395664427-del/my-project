import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(12000);
console.log(JSON.stringify(await page.evaluate(()=>Array.from(document.querySelectorAll('video')).map(v=>({src:v.currentSrc.split('/').pop(),rs:v.readyState,t:+v.currentTime.toFixed(1),paused:v.paused,err:v.error?.code,vw:v.videoWidth,vh:v.videoHeight}))),null,1));
await browser.close();
