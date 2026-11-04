import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=160',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(9000);
await page.screenshot({path:'/tmp/tension_final.png',timeout:12000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
await browser.close();
