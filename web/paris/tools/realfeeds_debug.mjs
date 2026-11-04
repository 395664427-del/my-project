import { chromium } from 'playwright-core';
const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required','--use-angle=metal','--ignore-gpu-blocklist']});
const page=await browser.newPage({viewport:{width:1600,height:950}});
const logs=[];page.on('console',m=>logs.push(m.type()+': '+m.text().slice(0,200)));page.on('pageerror',e=>logs.push('ERR '+e.message.slice(0,200)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0',{waitUntil:'load',timeout:30000});
await page.waitForTimeout(10000);
console.log(JSON.stringify(await page.evaluate(()=>({s:window.__PARIS__.getState(),mods:Object.fromEntries(Object.entries(window.__PARIS__.modules||{}).map(([k,v])=>[k,!!v])),real:!!window.__PARIS__.runtime.realFeeds,feeds:!!window.__PARIS__.runtime.feeds,previews:Object.keys(window.__PARIS__.evidencePreviews||{}),errors:window.__PARIS__.getState().errors})),null,1));
console.log('LOGS',logs.slice(-15));
await browser.close();
