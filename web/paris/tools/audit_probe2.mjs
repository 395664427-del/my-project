import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1400,height:900}});
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(20000);
console.log(JSON.stringify(await page.evaluate(()=>{const S=window.__PARIS__,a=S.scene?.getAudit?.()||{},sm=S.scene?.getMetrics?.()||{},rm=S.runtime.realFeeds?.getMetrics?.()||{};return {state:S.getState(),audit:{coveredPct:a.coveredPct,overlapPct:a.overlapPct,blindPct:a.blindPct,areaM2:a.areaM2,clusters:a.clusters?.length},sceneCov:sm.coverage,realCov:rm.coverage,camPos:S.scene?.camera?.position?.toArray?.(),ui:{cover:document.getElementById('auditCover')?.textContent,overlap:document.getElementById('auditOverlap')?.textContent,blind:document.getElementById('auditBlind')?.textContent,estHidden:document.getElementById('auditEst')?.hidden}};}),null,1));
await browser.close();
