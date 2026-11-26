import { chromium } from 'playwright-core';
import fs from 'fs';
const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal','--ignore-gpu-blocklist','--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
page.on('console', m => { const t=m.text(); if(!t.includes('[scene]')||t.includes('error')) console.log('console:', t.slice(0,240)); });
page.on('pageerror', e => console.log('pageerror:', e.message.slice(0,300)));
await page.goto('http://127.0.0.1:8899/paris/?intro=0&modal=0', { waitUntil: 'load', timeout: 30000 });
await page.waitForTimeout(6000);
// dismiss intro if present
const enter = page.locator('#introEnter, .intro-enter, [data-intro-enter]');
if (await enter.count()) { try { await enter.first().click({timeout:2000}); } catch(e){} }
await page.waitForTimeout(7000);
await page.screenshot({ path: '/tmp/main_t0.png' });
const state = await page.evaluate(() => window.__PARIS__?.getState?.() ?? null);
console.log('STATE', JSON.stringify(state));
const counts = await page.evaluate(() => ({
  messages: document.querySelectorAll('.agent-msg, .msg, [data-msg]').length,
  feeds: document.querySelectorAll('.feed-canvas').length,
  errors: window.__PARIS__?.errors?.slice(0,4) || [],
  metrics: window.__PARIS__?.runtime?.lastMetrics || null,
  sceneReal: window.__PARIS__?.runtime?.sceneReal,
  feedsReal: window.__PARIS__?.runtime?.feedsReal,
  agentReal: window.__PARIS__?.runtime?.agentReal,
  audioReal: window.__PARIS__?.runtime?.audioReal,
}));
console.log('COUNTS', JSON.stringify(counts));
const feeds = await page.evaluate(() => Array.from(document.querySelectorAll('.feed-canvas')).map(c => c.toDataURL('image/jpeg',0.85)));
feeds.forEach((d,i)=>{ if(d) fs.writeFileSync(`/tmp/feed_${i}.jpg`, Buffer.from(d.split(',')[1], 'base64')); });
console.log('FEEDS', feeds.length, feeds.map(d=>d?d.length:0));
await browser.close();
