#!/usr/bin/env node
/**
 * extract_video_url.js — 通用视频直链提取脚本（playwright-core + 本机 Edge/Chrome 无头浏览器）
 *
 * 用法:
 *   node extract_video_url.js <视频页面URL> [输出JSON路径] [--wait 毫秒] [--timeout 毫秒]
 *
 * 示例:
 *   node extract_video_url.js "https://haokan.baidu.com/v?vid=123456" result.json
 *   node extract_video_url.js "https://example.com/video/1" out.json --wait 12000
 *
 * 输出: JSON 文件，含 videoElements(页面video元素) / candidates(按优先级排序的直链) / apiUrls / title
 * 退出码: 0=成功  1=运行失败  2=缺少 playwright-core（先 npm install playwright-core）
 *
 * 原理: 真实浏览器加载页面 → 模拟点击播放 → 监听网络请求捕获媒体直链 + 读取 <video> src。
 *       直链可能带时效签名(如 auth_key)，提取后须立即下载。
 */
'use strict';

const fs = require('fs');
const path = require('path');

// ---------- 参数解析 ----------
const args = process.argv.slice(2);
const url = args.find(a => !a.startsWith('--'));
if (!url) {
  console.error('Usage: node extract_video_url.js <videoPageUrl> [outJson] [--wait ms] [--timeout ms]');
  process.exit(1);
}
const outPath = args.find((a, i) => !a.startsWith('--') && i > args.indexOf(url)) ||
  path.join(process.cwd(), 'video_extract_result.json');
const waitMs = (() => { const i = args.indexOf('--wait'); return i >= 0 ? parseInt(args[i + 1], 10) || 9000 : 9000; })();
const gotoTimeout = (() => { const i = args.indexOf('--timeout'); return i >= 0 ? parseInt(args[i + 1], 10) || 45000 : 45000; })();

// ---------- playwright-core 解析（多路径兜底） ----------
function loadPlaywright() {
  const candidates = [
    path.join(process.cwd(), 'node_modules', 'playwright-core'),
    path.join(__dirname, 'node_modules', 'playwright-core'),
    path.join(__dirname, '..', '..', '..', '..', 'node_modules', 'playwright-core'),
    'playwright-core'
  ];
  for (const c of candidates) {
    try { return require(c); } catch (e) { /* try next */ }
  }
  return null;
}
const pw = loadPlaywright();
if (!pw) {
  console.error('MISSING playwright-core. Run: npm install playwright-core  (in current directory)');
  process.exit(2);
}

// ---------- 本机浏览器路径（按优先级尝试） ----------
const BROWSER_CANDIDATES = [
  process.env.BROWSER_PATH,
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe'
].filter(Boolean);
const browserPath = BROWSER_CANDIDATES.find(p => fs.existsSync(p));
if (!browserPath) {
  console.error('NO local Edge/Chrome found. Set env BROWSER_PATH to browser exe.');
  process.exit(1);
}

// ---------- 媒体直链匹配规则 ----------
const MEDIA_RE = /\.(mp4|m3u8|webm|flv)(\?|$)/i;
const MEDIA_HINT_RE = /(videourl|playurl|play_url|getplay|mediaurl|video\/detail|\.mp4|m3u8|mediago|vd\d*\.)/i;

const result = {
  url, browserPath, title: null,
  videoElements: [],   // 页面上 <video> 元素信息
  candidates: [],      // 按优先级排序的可下载直链
  requestMedia: [],    // 网络请求中捕获的媒体直链
  apiUrls: [],         // 可疑的视频信息接口（调试用）
  errors: []
};

(async () => {
  const { chromium } = pw;
  const browser = await chromium.launch({
    executablePath: browserPath,
    headless: true,
    args: ['--disable-blink-features=AutomationControlled', '--no-sandbox', '--mute-audio']
  });
  const ctx = await browser.newContext({
    userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    viewport: { width: 1440, height: 900 },
    locale: 'zh-CN'
  });
  const page = await ctx.newPage();

  page.on('request', r => {
    const u = r.url();
    if (MEDIA_RE.test(u) && !result.requestMedia.includes(u)) result.requestMedia.push(u);
  });
  page.on('response', r => {
    const u = r.url();
    if (MEDIA_HINT_RE.test(u) && !MEDIA_RE.test(u) && !result.apiUrls.includes(u)) result.apiUrls.push(u);
    if (MEDIA_RE.test(u) && !result.requestMedia.includes(u)) result.requestMedia.push(u);
  });
  page.on('pageerror', e => result.errors.push('pageerror: ' + String(e.message).slice(0, 200)));

  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: gotoTimeout });
    await page.waitForTimeout(4000);

    // 模拟点击播放按钮（多种常见选择器，逐个尝试）
    const playSelectors = ['.videoPlayBtn', '.hqvideo-play-btn', '[class*="play-btn"]', '[class*="playBtn"]',
      '[class*="play_button"]', 'video', '.video-player', '[class*="player"]'];
    for (const sel of playSelectors) {
      try {
        const el = await page.$(sel);
        if (el) { await el.click({ timeout: 2500 }); break; }
      } catch (e) { /* 下一个 */ }
    }
    await page.waitForTimeout(Math.max(2000, waitMs - 4000));

    result.title = await page.title().catch(() => null);

    // 读取所有 frame 中的 video 元素（部分站点视频在 iframe 里）
    result.videoElements = [];
    for (const frame of page.frames()) {
      try {
        const vids = await frame.evaluate(() =>
          Array.from(document.querySelectorAll('video')).map(v => ({
            src: v.src || '', currentSrc: v.currentSrc || '',
            sources: Array.from(v.querySelectorAll('source')).map(s => s.src || ''),
            duration: v.duration || null
          })));
        result.videoElements.push(...vids.filter(v => v.src || v.currentSrc || v.sources.length));
      } catch (e) { /* frame 不可读则跳过 */ }
    }
  } catch (e) {
    result.errors.push('main: ' + String(e.message).slice(0, 300));
  }

  await browser.close();

  // ---------- 候选直链分级 ----------
  const elementSrcs = [];
  for (const v of result.videoElements) {
    for (const s of [v.currentSrc, v.src, ...v.sources]) if (s) elementSrcs.push(s);
  }
  const mp4First = arr => arr.filter(u => /\.mp4(\?|$)/i.test(u)).concat(arr.filter(u => !/\.mp4(\?|$)/i.test(u)));
  result.candidates = Array.from(new Set([
    ...mp4First(elementSrcs),          // 1) video 元素当前播放地址（最可靠）
    ...mp4First(result.requestMedia),  // 2) 网络请求捕获
  ]));

  fs.writeFileSync(outPath, JSON.stringify(result, null, 2), 'utf-8');
  console.log('DONE candidates=' + result.candidates.length +
    ' elements=' + result.videoElements.length +
    ' requestMedia=' + result.requestMedia.length +
    ' out=' + outPath);
  if (result.candidates.length === 0) process.exit(1);
})().catch(e => {
  result.errors.push('fatal: ' + String(e.message).slice(0, 300));
  try { fs.writeFileSync(outPath, JSON.stringify(result, null, 2), 'utf-8'); } catch (_) {}
  console.error('FATAL ' + e.message);
  process.exit(1);
});
