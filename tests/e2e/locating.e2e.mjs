// "Near me" when the browser is slow, fails or never answers (owner report, 2026-12-08: "it understanding where I am is the problem").
// Scripted geolocation: each call to getCurrentPosition takes the next step ('ok', 'unavailable', 'timeout', 'denied', 'never').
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

async function open(steps) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1 });
  await context.addInitScript((s) => {
    window.__geo = { steps: [...s], calls: [] };
    const pos = { coords: { latitude: 47.3779, longitude: 8.5403, accuracy: 50 }, timestamp: Date.now() };
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition(ok, err, opts) {
          window.__geo.calls.push(opts || {});
          const step = window.__geo.steps.shift() || 'never';
          if (step === 'ok') setTimeout(() => ok(pos), 50);
          else if (step === 'unavailable') setTimeout(() => err({ code: 2, message: 'unavailable' }), 50);
          else if (step === 'timeout') setTimeout(() => err({ code: 3, message: 'timeout' }), 50);
          else if (step === 'denied') setTimeout(() => err({ code: 1, message: 'denied' }), 50);
        },
        watchPosition: () => 1,
        clearWatch() {},
      },
    });
    Object.defineProperty(navigator, 'permissions', { configurable: true, value: { query: () => Promise.resolve({ state: 'prompt' }) } });
  }, steps);
  const page = await context.newPage();
  await routeOffline(page);
  await page.goto(`${app.react}/`);
  await page.waitForSelector('.venue-card', { timeout: 20000, state: 'attached' });
  return { page, context };
}
const cards = (page) => page.locator('.venue-card').count();

test('while the browser is still working it says so, then explains that it may be waiting for permission', { skip: skip() }, async () => {
  const { page, context } = await open(['never']);
  assert.equal((await page.textContent('.near-status')).trim(), 'Locating you…');
  await page.waitForFunction(() => /still locating/i.test(document.querySelector('.near-status')?.textContent || ''), null, { timeout: 9000 });
  assert.match(await page.textContent('.near-status'), /permission/i);
  assert.ok((await cards(page)) > 0, 'the list is usable meanwhile');
  await context.close();
});

test('regression: a failed automatic lookup is not silent: it says so and offers Try again', { skip: skip() }, async () => {
  const { page, context } = await open(['unavailable']);
  await page.waitForSelector('.near-error', { timeout: 3000 });
  assert.match(await page.textContent('.near-error'), /could not work out where you are/i);
  assert.equal(await page.locator('.near-retry').count(), 1);
  assert.ok((await cards(page)) > 20, 'the whole country is still listed');
  await context.close();
});

test('a lookup that times out says it took too long', { skip: skip() }, async () => {
  const { page, context } = await open(['timeout']);
  await page.waitForSelector('.near-error', { timeout: 3000 });
  assert.match(await page.textContent('.near-error'), /took too long/i);
  assert.equal(await page.locator('.near-retry').count(), 1);
  await context.close();
});

test('Try again looks again, and on success turns Near me on and removes the message', { skip: skip() }, async () => {
  const { page, context } = await open(['unavailable', 'ok']);
  await page.waitForSelector('.near-retry', { timeout: 3000 });
  await page.click('.near-retry');
  await page.waitForFunction(() => document.querySelector('.near-me-group .filter-pill[aria-pressed="true"]'), null, { timeout: 5000 });
  assert.equal(await page.locator('.near-error').count(), 0);
  assert.equal(await page.locator('.near-retry').count(), 0);
  assert.equal(await page.evaluate(() => window.__geo.calls.length), 2);
  await context.close();
});

test('a denied permission stays silent (the visitor said no; no nagging)', { skip: skip() }, async () => {
  const { page, context } = await open(['denied']);
  await page.waitForTimeout(800);
  assert.equal(await page.locator('.near-error').count(), 0);
  assert.equal(await page.locator('.near-retry').count(), 0);
  await context.close();
});

test('the automatic lookup accepts a recent cached fix and waits long enough for a slow first one', { skip: skip() }, async () => {
  const { page, context } = await open(['ok']);
  const opts = await page.evaluate(() => window.__geo.calls[0]);
  assert.equal(opts.enableHighAccuracy, false, 'a coarse fix is enough and much faster');
  assert.ok(opts.maximumAge >= 300000, `maximumAge ${opts.maximumAge}`);
  assert.ok(opts.timeout >= 15000, `timeout ${opts.timeout}`);
  await context.close();
});
