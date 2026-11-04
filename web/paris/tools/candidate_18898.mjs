import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
for (const [name,t] of [['gather',100],['tension',160]]) {
  const page=await browser.newPage({viewport:{width:1600,height:950}});
  const errs=[];page.on('console',m=>{if(m.text().includes('error'))errs.push(m.text().slice(0,100));});
  await page.goto(`http://127.0.0.1:18898/web/paris/?intro=0&modal=0&t=${t}`,{waitUntil:'load',timeout:30000});
  await page.waitForTimeout(11000);
  await page.mouse.click(700,600);
  const r=await page.evaluate(()=>{const e=document.getElementById('evImg');const empty=document.getElementById('evEmpty');const a=window.__PARIS__.runtime.audio;return {s:window.__PARIS__.getState(),using:window.__PARIS__.scene?.getStats?.().usingGlb,evSrc:e?.src?.slice(0,30),evDisplay:e?.style.display,kind:document.getElementById('evKind')?.textContent,empty:empty?.hidden,audio:a?.state?.()};});
  console.log(name,JSON.stringify(r).slice(0,900),'ERR',errs.slice(0,2));
  await page.screenshot({path:`/tmp/cand_${name}.png`,timeout:10000}).catch(e=>console.log('SHOT',String(e).slice(0,50)));
  await page.close();
}
await browser.close();
