// Numbered cluster markers, the list order and the card wording in the built React app (real Leaflet).
// Written from the owner's review of 2026-12 (390 px phone, 1440 px desktop): ~140 large pins covered each other at the whole-country view,
// the first card on the phone was a "Possible" venue, and a card said "website was read, no Guinness text" next to "(not checked)".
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

async function open({ device } = {}) {
  const options = device ? { ...pw.devices[device], deviceScaleFactor: 1 } : { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 };
  const context = await browser.newContext(options);
  await context.addInitScript(() => localStorage.setItem('guinness.nearMe', '{"mode":"off"}'));
  const page = await context.newPage();
  await routeOffline(page);
  await page.goto(`${app.react}/`);
  await page.waitForSelector('.venue-card', { state: 'attached', timeout: 20000 });
  await page.waitForSelector('.leaflet-tile', { state: 'attached' });
  await page.waitForTimeout(1800); // the opening fly-to animation
  return { page, context };
}

// What the map draws: numbered clusters (with their numbers) and single venue pins.
const drawn = (page) =>
  page.evaluate(() => ({
    clusters: [...document.querySelectorAll('.pin-cluster')].map((c) => Number(c.textContent)),
    pins: document.querySelectorAll('.custom-pint-marker').length,
  }));
const total = (d) => d.clusters.reduce((a, b) => a + b, 0) + d.pins;

test('country view: nearby venues are grouped into numbered clusters instead of ~140 overlapping pins; every venue is still counted once', { skip: skip() }, async () => {
  const { page, context } = await open();
  const d = await drawn(page);
  assert.ok(d.clusters.length >= 3, `clusters are drawn: ${JSON.stringify(d)}`);
  assert.ok(d.clusters.length + d.pins < 80, `far fewer markers than venues: ${d.clusters.length + d.pins}`);
  const venues = (await (await fetch(`${app.react}/api/venues?city=all&mode=demo`)).json()).venues;
  const serving = venues.filter((v) => !['no_guinness', 'unverified', undefined].includes(v.guinnessSummary?.status) && Number.isFinite(v.lat));
  assert.equal(total(d), serving.length, 'clusters and pins together stand for every venue in the filter, none lost or counted twice');
  await context.close();
});

test('zooming in splits clusters; a cluster takes its status colour and zooms in when tapped', { skip: skip() }, async () => {
  const { page, context } = await open();
  const before = await drawn(page);
  const statuses = await page.$$eval('.pin-cluster', (c) => c.map((x) => x.className.match(/pin-cluster-(\w+)/)?.[1]));
  assert.ok(statuses.every((st) => ['confirmed_draught', 'cans_or_bottles', 'likely_serves', 'no_guinness', 'unverified'].includes(st)), `every cluster carries a status colour: ${statuses}`);
  const big = page.locator('.pin-cluster').filter({ hasText: String(Math.max(...before.clusters)) }).first();
  await big.click({ force: true });
  await page.waitForTimeout(1400);
  const after = await drawn(page);
  assert.ok(after.clusters.length + after.pins > 0);
  assert.ok(Math.max(...after.clusters, 0) < Math.max(...before.clusters), `the biggest cluster got smaller: ${Math.max(...before.clusters)} -> ${Math.max(...after.clusters, 0)}`);
  for (let i = 0; i < 4; i += 1) {
    await page.locator('.leaflet-control-zoom-in').click();
    await page.waitForTimeout(500);
  }
  const close = await drawn(page);
  assert.ok(close.pins > after.pins || close.clusters.length === 0, `single pins appear as the visitor zooms in: ${JSON.stringify(close)}`);
  await context.close();
});

test('the list starts with the best-evidenced venues: Confirmed first, never a Possible before a Confirmed', { skip: skip() }, async () => {
  for (const device of [undefined, 'iPhone 13']) {
    const { page, context } = await open({ device });
    if (device) await page.locator('.mobile-nav button:has-text("List")').click();
    const labels = await page.$$eval('.venue-card .status-badge', (b) => b.map((x) => x.textContent.trim()));
    assert.ok(labels.length > 3, 'cards are listed');
    const rank = (l) => (l.startsWith('Confirmed (cans') ? 1 : l.startsWith('Confirmed') ? 0 : l.startsWith('Possible') ? 2 : 3);
    assert.ok(labels.every((l, i) => i === 0 || rank(l) >= rank(labels[i - 1])), `${device || 'desktop'}: ${labels.join(' | ')}`);
    assert.ok(rank(labels[0]) <= 1, `${device || 'desktop'}: the first card is Confirmed, not "${labels[0]}"`);
    await context.close();
  }
});

test('no card says its website was read and also that it was "not checked"', { skip: skip() }, async () => {
  const { page, context } = await open();
  await page.getByRole('button', { name: /^Show All$/ }).first().click();
  await page.waitForTimeout(600);
  const texts = await page.$$eval('.venue-card', (cards) => cards.map((c) => c.textContent));
  assert.ok(texts.length > 50);
  const contradictions = texts.filter((t) => /website was read/i.test(t) && /\(not checked\)/i.test(t));
  assert.equal(contradictions.length, 0, contradictions.slice(0, 2).join(' || '));
  assert.ok(texts.some((t) => /Irish-sounding name only: its website was read and doesn't mention Guinness/.test(t)), 'the explained wording is shown');
  await context.close();
});
