// Regenerates the PNG icons (public/icon-192.png, icon-512.png, apple-touch-icon.png) from public/icon.svg.
// Needs Playwright (preinstalled in the cloud sessions; otherwise `npm i -D playwright`).   node scripts/make_icons.mjs
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const svg = fs.readFileSync(path.join(root, 'public', 'icon.svg'), 'utf8');
const sizes = { 'icon-192.png': 192, 'icon-512.png': 512, 'apple-touch-icon.png': 180 };

const browser = await chromium.launch();
for (const [file, size] of Object.entries(sizes)) {
  const page = await browser.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
  await page.setContent(`<body style="margin:0;background:#0d0b09"><img src="data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}" width="${size}" height="${size}" style="display:block"></body>`);
  await page.screenshot({ path: path.join(root, 'public', file), clip: { x: 0, y: 0, width: size, height: size } });
  await page.close();
  console.log('wrote', file);
}
await browser.close();
