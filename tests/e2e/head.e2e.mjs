// The built React page: Leaflet comes with the build (no request to a CDN), the map still works, and the page has one main heading.
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadPlaywright, startApp, haveLeaflet, haveBuild } from './helpers.mjs';

const pw = loadPlaywright();
const unavailable = !pw ? 'Playwright is not installed' : !haveLeaflet() ? 'leaflet dev dependency missing (npm install)' : !haveBuild() ? 'dist/ missing (npm run build)' : false;
const skip = () => unavailable;

let app;
let browser;
test.before(async () => {
  if (unavailable) return;
  app = await startApp();
  browser = await pw.chromium.launch();
});
test.after(async () => {
  await browser?.close();
  app?.stop();
});

test('regression: no request goes to unpkg.com, Leaflet is there and the map and pins are drawn', { skip: skip() }, async () => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  await context.addInitScript(() => localStorage.setItem('guinness.nearMe', '{"mode":"off"}'));
  const page = await context.newPage();
  const cdn = [];
  page.on('request', (r) => { if (/unpkg\.com|cdn\.jsdelivr|cdnjs/.test(r.url())) cdn.push(r.url()); });
  await page.route(/fonts\.(googleapis|gstatic)\.com|tile\.openstreetmap|basemaps\.cartocdn/, (r) => r.abort()); // fonts and tiles need the internet
  await page.goto(`${app.react}/`);
  await page.waitForSelector('.leaflet-container', { timeout: 20000 });
  await page.waitForSelector('.pin-cluster, .custom-pint-marker', { timeout: 20000 });
  assert.deepEqual(cdn, [], 'Leaflet is bundled');
  assert.equal(await page.evaluate(() => typeof window.L?.map), 'function');
  const zoomBox = await page.locator('.leaflet-control-zoom').boundingBox();
  assert.ok(zoomBox && zoomBox.width > 20, 'the Leaflet stylesheet is applied (the zoom control is laid out)');
  await context.close();
});

test('the page has exactly one main heading, the brand', { skip: skip() }, async () => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  await page.route(/fonts\.(googleapis|gstatic)\.com|tile\.openstreetmap|basemaps\.cartocdn|unpkg\.com/, (r) => r.abort());
  await page.goto(`${app.react}/`);
  await page.waitForSelector('.brand-title', { timeout: 20000 });
  await page.waitForSelector('.venue-card', { state: 'attached', timeout: 20000 }); // let the page finish loading its venues before the test ends
  const headings = await page.$$eval('h1', (h) => h.map((x) => x.textContent.trim().replace(/\s+/g, ' ')));
  assert.equal(headings.length, 1, `h1 headings: ${JSON.stringify(headings)}`);
  assert.match(headings[0], /^Guinness Guide/);
  await context.close();
});
