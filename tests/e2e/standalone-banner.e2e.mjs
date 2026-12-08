// The standalone page's "Where this data comes from" banner (owner review of 2026-12). It said "Checked 26,614 venues (28,239 with websites;
// 28,239 websites read; the rest could not be checked)": more venues with websites than venues checked, "read" meaning "tried" (20,640 were
// really read), and "OpenStreetMap" as the only source although Overture Maps supplies most of the websites. With no crawl stats at all it
// showed invented defaults.
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadPlaywright, startApp, routeOffline, haveLeaflet, haveBuild } from './helpers.mjs';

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

async function open(mutate) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  await routeOffline(page);
  if (mutate) {
    await page.route('**/api/venues*', async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      await route.fulfill({ response: res, json: mutate(body) });
    });
  }
  await page.goto(`${app.standalone}/`);
  await page.waitForSelector('.venue-card, [data-venue-id]', { state: 'attached', timeout: 20000 });
  return { page, context };
}

test('the banner tells the truth: venues with a website, how many could be read, how many could not, and both sources', { skip: skip() }, async () => {
  const stats = (await (await fetch(`${app.standalone}/api/venues?city=all&mode=demo`)).json()).swissCrawlStats;
  const withSite = stats.totalVenuesWithWebsite;
  const read = stats.venuesWithWebsiteReachable;
  assert.ok(withSite > read && read > 0, 'the real stats are consistent');
  const { page, context } = await open();
  const banner = (await page.locator('#sidebar-mount').textContent()).replace(/\s+/g, ' ');
  assert.ok(banner.includes(`${withSite.toLocaleString('en-US')} Swiss venues with a website`), banner.slice(0, 400));
  assert.ok(banner.includes(`${read.toLocaleString('en-US')} websites could be read`), 'the number really read, not the number tried');
  assert.ok(banner.includes(`${(withSite - read).toLocaleString('en-US')} could not`), 'and how many could not be read');
  assert.match(banner, /OpenStreetMap/);
  assert.match(banner, /Overture Maps/);
  assert.doesNotMatch(banner, /Checked [\d,]+ Swiss hospitality venues/, 'no more "checked" count that is smaller than the websites count');
  await context.close();
});

test('without crawl stats the banner is left out instead of showing invented numbers', { skip: skip() }, async () => {
  const { page, context } = await open((body) => ({ ...body, swissCrawlStats: {} }));
  const text = (await page.locator('#sidebar-mount').textContent()).replace(/\s+/g, ' ');
  assert.doesNotMatch(text, /Where this data comes from/);
  assert.doesNotMatch(text, /26,613|1,912|9,459/, 'the old made-up defaults');
  assert.match(text, /venues confirmed to serve Guinness/, 'the rest of the sidebar is still there');
  await context.close();
});

test('regression: the map buttons never sit on the map-style switcher or the zoom control, with or without the detail panel (owner review: they overlapped once a venue was open)', { skip: skip() }, async () => {
  for (const width of [1920, 1440, 1280, 1024]) {
    const context = await browser.newContext({ viewport: { width, height: 800 }, deviceScaleFactor: 1 });
    const page = await context.newPage();
    await routeOffline(page);
    await page.goto(`${app.standalone}/`);
    await page.waitForSelector('.venue-card, [data-venue-id]', { state: 'attached', timeout: 20000 });
    await page.waitForSelector('.map-scan-buttons');
    const overlap = () =>
      page.evaluate(() => {
        const a = document.querySelector('.map-scan-buttons').getBoundingClientRect();
        const b = document.querySelector('#map-style-switcher').getBoundingClientRect();
        const z = document.querySelector('.leaflet-control-zoom')?.getBoundingClientRect();
        const hit = (r) => r && a.left < r.right && a.right > r.left && a.top < r.bottom && a.bottom > r.top;
        const pane = document.querySelector('.map-pane, #map')?.getBoundingClientRect();
        return { overlap: hit(b) || hit(z), outside: pane ? a.left < pane.left - 1 || a.right > pane.right + 1 : false, a: [Math.round(a.left), Math.round(a.right)], b: [Math.round(b.left), Math.round(b.right)] };
      });
    let o = await overlap();
    assert.equal(o.overlap, false, `${width}px, no venue open: ${JSON.stringify(o)}`);
    assert.equal(o.outside, false, `${width}px: inside the map`);
    await page.locator('.venue-card, [data-venue-id]').first().click();
    await page.waitForTimeout(700);
    o = await overlap();
    assert.equal(o.overlap, false, `${width}px, venue open: ${JSON.stringify(o)}`);
    assert.equal(o.outside, false, `${width}px, venue open: inside the map`);
    await context.close();
  }
});
