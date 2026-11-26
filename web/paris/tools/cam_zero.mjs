import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--use-angle=metal','--ignore-gpu-blocklist']});
for(const t of [90,170,300]){
 const page=await browser.newPage({viewport:{width:1400,height:850}});
 await page.goto(`http://127.0.0.1:8899/paris/?intro=0&modal=0&t=${t}`,{waitUntil:'load',timeout:30000});
 await page.waitForTimeout(5000); await page.evaluate(()=>window.__PARIS__.ui.openCamera('cam-07')); await page.waitForTimeout(1200);
 console.log(t,JSON.stringify(await page.evaluate(()=>({persons:document.getElementById('monPersons')?.textContent,sum:document.getElementById('monReportSum')?.textContent,dets:document.getElementById('monDets')?.innerText}))));
 await page.close();
}
await browser.close();
