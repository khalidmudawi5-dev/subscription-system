// Usage: node render.js stills <t1,t2,...> <outdir>   |   node render.js video <out.mp4> [fps]
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

(async () => {
  const [mode, arg, arg2] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  await page.goto('file://' + path.join(__dirname, 'animation.html'));
  await page.evaluate(() => window.ready);
  const grab = async (t) => {
    const b64 = await page.evaluate((t) => { window.renderFrame(t); return document.getElementById('c').toDataURL('image/jpeg', 0.93).split(',')[1]; }, t);
    return Buffer.from(b64, 'base64');
  };
  if (mode === 'stills') {
    fs.mkdirSync(arg2, { recursive: true });
    for (const t of arg.split(',').map(Number)) fs.writeFileSync(path.join(arg2, `t_${t.toFixed(1)}.jpg`), await grab(t));
  } else {
    const fps = Number(arg2 || 30);
    const total = await page.evaluate(() => window.TOTAL);
    const n = Math.round(total * fps);
    const ff = spawn('ffmpeg', ['-y', '-hide_banner', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
      '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p', arg], { stdio: ['pipe', 'inherit', 'inherit'] });
    for (let i = 0; i < n; i++) {
      const buf = await grab(i / fps);
      if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
      if (i % 300 === 0) console.log(`frame ${i}/${n}`);
    }
    ff.stdin.end();
    await new Promise(r => ff.on('close', r));
  }
  await browser.close();
})();
