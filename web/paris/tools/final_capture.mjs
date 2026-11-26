import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader']});
for (const [name,t] of [['main',0],['clash',250]]) {
  const page=await browser.newPage({viewport:{width:1920,height:1080}});
  await page.goto(`http://127.0.0.1:8899/paris/?intro=0&modal=0${t?`&t=${t}`:''}`,{waitUntil:'load',timeout:30000});
  await page.waitForTimeout(14000);
  await page.screenshot({path:`/tmp/final2_${name}.png`,timeout:15000}).catch(e=>console.log('SHOT',name,String(e).slice(0,50)));
  console.log(name,JSON.stringify(await page.evaluate(()=>({s:window.__PARIS__.getState(),feed:document.querySelectorAll('#feedRow canvas').length,collab:document.getElementById('collabCard')?.innerText.slice(0,90)}))));
  await page.close();
}
// report at clash, 1600, scroll to evidence
const page=await browser.newPage({viewport:{width:1600,height:950}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0&t=250',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(12000);
await page.evaluate(async()=>{const a=window.__PARIS__.runtime.agent;await a.generateReport();window.__PARIS__.ui.openReport();});
await page.waitForTimeout(1200);
await page.evaluate(()=>{const f=document.getElementById('rdFrame');try{f.contentWindow.scrollTo(0,900);}catch(e){}});
await page.waitForTimeout(600);
await page.screenshot({path:'/tmp/final2_report.png',timeout:15000}).catch(e=>console.log('SHOT report',String(e).slice(0,50)));
await browser.close();
