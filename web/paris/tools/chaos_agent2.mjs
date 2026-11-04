import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:850}}); const logs=[];page.on('console',m=>{if(/agent|audio|sfx|amb|error/i.test(m.text()))logs.push(m.text().slice(0,160));});
await page.goto('http://127.0.0.1:18898/web/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000}); await page.waitForTimeout(5000); await page.mouse.click(600,500); await page.waitForTimeout(300);
console.log('AUDIO0',JSON.stringify(await page.evaluate(()=>window.__PARIS__.runtime.audio?.state?.())));
await page.evaluate(()=>window.__PARIS__.agent.jumpTo('clash')); await page.waitForTimeout(2500);
console.log('AGENT',JSON.stringify(await page.evaluate(()=>({seg:window.__PARIS__.agent.getState().segmentId,state:window.__PARIS__.runtime.audio.state()})))); console.log(logs.slice(-20));
await browser.close();
