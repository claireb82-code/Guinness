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
    window.__geo = { steps: [...s], calls: [], watchCalls: [] };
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
        watchPosition(ok, err, opts) {
          window.__geo.watchCalls.push(opts || {});
          const step = window.__geo.steps.shift() || 'never';
          if (step === 'ok') setTimeout(() => ok(pos), 50);
          else if (step === 'unavailable') setTimeout(() => err({ code: 2, message: 'unavailable' }), 50);
          else if (step === 'timeout') setTimeout(() => err({ code: 3, message: 'timeout' }), 50);
          else if (step === 'denied') setTimeout(() => err({ code: 1, message: 'denied' }), 50);
          return 1;
        },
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
  const { page, context } = await open(['unavailable', 'unavailable']);
  await page.waitForSelector('.near-error', { timeout: 3000 });
  assert.match(await page.textContent('.near-error'), /could not work out where you are/i);
  assert.equal(await page.locator('.near-retry').count(), 1);
  assert.ok((await cards(page)) > 20, 'the whole country is still listed');
  await context.close();
});

test('a lookup that times out says it took too long', { skip: skip() }, async () => {
  const { page, context } = await open(['timeout', 'timeout']);
  await page.waitForSelector('.near-error', { timeout: 3000 });
  assert.match(await page.textContent('.near-error'), /took too long/i);
  assert.equal(await page.locator('.near-retry').count(), 1);
  await context.close();
});

test('Try again looks again, and on success turns Near me on and removes the message', { skip: skip() }, async () => {
  const { page, context } = await open(['unavailable', 'unavailable', 'ok']);
  await page.waitForSelector('.near-retry', { timeout: 3000 });
  await page.click('.near-retry');
  await page.waitForFunction(() => document.querySelector('.near-me-group .filter-pill[aria-pressed="true"]'), null, { timeout: 5000 });
  assert.equal(await page.locator('.near-error').count(), 0);
  assert.equal(await page.locator('.near-retry').count(), 0);
  assert.equal(await page.evaluate(() => window.__geo.calls.length), 2, 'one fresh lookup per press of Try again');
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
  const { page, context } = await open(['timeout', 'ok']);
  await page.waitForFunction(() => window.__geo.watchCalls.length > 0, null, { timeout: 5000 });
  const { first, watch } = await page.evaluate(() => ({ first: window.__geo.calls[0], watch: window.__geo.watchCalls[0] }));
  assert.equal(first.enableHighAccuracy, false, 'a coarse fix is enough and much faster');
  assert.ok(first.maximumAge >= 300000, `maximumAge ${first.maximumAge}`);
  assert.ok(first.timeout + watch.timeout >= 15000, `total wait ${first.timeout + watch.timeout} ms`);
  await context.close();
});

test('regression: a first lookup that times out is not the end: the app keeps listening and uses the answer', { skip: skip() }, async () => {
  // Owner report 2026-12-10: desktop Chrome (permission already Allow) said "took too long" while Google Maps found the laptop at once.
  const { page, context } = await open(['timeout', 'ok']);
  await page.waitForFunction(() => document.querySelector('.near-me-group .filter-pill[aria-pressed="true"]'), null, { timeout: 5000 });
  assert.equal(await page.locator('.near-error').count(), 0, 'no error is shown when the second try works');
  assert.equal(await page.evaluate(() => window.__geo.watchCalls.length), 1);
  await context.close();
});

test('when both tries fail the message names what each one said, so it can be passed on', { skip: skip() }, async () => {
  const { page, context } = await open(['timeout', 'unavailable']);
  await page.waitForSelector('.near-details', { timeout: 3000 });
  const text = await page.textContent('.near-details');
  for (const needle of ['getCurrentPosition', 'timed out', 'watchPosition', 'unavailable', 'permission: prompt', 'tab: visible']) {
    assert.ok(text.includes(needle), `${needle} in: ${text}`);
  }
  assert.equal(await page.locator('.near-retry').count(), 1);
  await context.close();
});

async function openStandalone(steps) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1 });
  await context.addInitScript((s) => {
    window.__geo = { steps: [...s], calls: [], watchCalls: [], alerts: [] };
    window.alert = (m) => window.__geo.alerts.push(String(m));
    const pos = { coords: { latitude: 47.3779, longitude: 8.5403, accuracy: 50 }, timestamp: Date.now() };
    const answer = (ok, err) => {
      const step = window.__geo.steps.shift() || 'never';
      if (step === 'ok') setTimeout(() => ok(pos), 30);
      else if (step === 'timeout') setTimeout(() => err({ code: 3, message: 'Timeout expired' }), 30);
      else if (step === 'unavailable') setTimeout(() => err({ code: 2, message: 'unavailable' }), 30);
      else if (step === 'denied') setTimeout(() => err({ code: 1, message: 'denied' }), 30);
    };
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition(ok, err, opts) { window.__geo.calls.push(opts || {}); answer(ok, err); },
        watchPosition(ok, err, opts) { window.__geo.watchCalls.push(opts || {}); answer(ok, err); return 1; },
        clearWatch() {},
      },
    });
  }, steps);
  const page = await context.newPage();
  await routeOffline(page);
  await page.goto(`${app.standalone}/`);
  await page.waitForSelector('#btn-near-me', { timeout: 20000 });
  return { page, context };
}

test('regression: standalone page: a first lookup that times out is retried by listening, and no error pops up', { skip: skip() }, async () => {
  const { page, context } = await openStandalone(['timeout', 'ok']);
  await page.click('#btn-near-me');
  await page.waitForFunction(() => window.__geo.watchCalls.length === 1, null, { timeout: 5000 });
  await page.waitForTimeout(400);
  assert.deepEqual(await page.evaluate(() => window.__geo.alerts), []);
  await context.close();
});

test('standalone page: when both tries fail the pop-up says what the browser said', { skip: skip() }, async () => {
  const { page, context } = await openStandalone(['timeout', 'unavailable']);
  await page.click('#btn-near-me');
  await page.waitForFunction(() => window.__geo.alerts.length === 1, null, { timeout: 5000 });
  const text = (await page.evaluate(() => window.__geo.alerts))[0];
  for (const needle of ['getCurrentPosition', 'timed out', 'watchPosition', 'unavailable']) assert.ok(text.includes(needle), `${needle} in: ${text}`);
  await context.close();
});
