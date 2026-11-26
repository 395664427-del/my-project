import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(20000);
const out=await page.evaluate(()=>{
  const S=window.__PARIS__;
  return {
    state:S.getState(),
    audit:S.scene?.getAudit?.(),
    sceneMetrics:S.scene?.getMetrics?.(),
    realMetrics:S.runtime.realFeeds?.getMetrics?.(),
    camPos:S.scene?.camera?.position?.toArray?.(),
    uiAudit:{cover:document.getElementById('auditCover')?.textContent,overlap:document.getElementById('auditOverlap')?.textContent,blind:document.getElementById('auditBlind')?.textContent,estHidden:document.getElementById('auditEst')?.hidden}
  };
});
console.log(JSON.stringify(out,null,1).slice(0,3200));
await browser.close();
