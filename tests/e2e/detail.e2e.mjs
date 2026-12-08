// Owner review of 2026-12, in the built React app (real Leaflet, real API): the search hint is cut off on a phone, every venue shows "0 Mentions" and
// "Confirmed by 0 scouts", the evidence quote has no link to the page it came from, and the three filter rows eat the desktop screen.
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

async function open(options) {
  const context = await browser.newContext({ deviceScaleFactor: 1, ...options });
  await context.addInitScript(() => localStorage.setItem('guinness.nearMe', '{"mode":"off"}'));
  const page = await context.newPage();
  await routeOffline(page);
  await page.goto(`${app.react}/`);
  await page.waitForSelector('.venue-card', { state: 'attached', timeout: 20000 });
  await page.waitForTimeout(800);
  return { page, context };
}

async function openVenue(page, name) {
  await page.fill('input.stout-input', name);
  await page.waitForTimeout(500);
  await page.locator('.venue-card', { hasText: name }).first().click();
  await page.waitForSelector('.detail-drawer');
}

test('the detail panel has no empty "0 Mentions" / "0 scouts" sections, but keeps the way to tell us what you saw', { skip: skip() }, async () => {
  const { page, context } = await open({ viewport: { width: 1440, height: 900 } });
  await openVenue(page, "Kennedy's Irish Pub");
  const text = await page.locator('.detail-drawer').innerText();
  assert.doesNotMatch(text, /Google Reviews Mention Check|0 Mentions|Confirmed by\s+0\s+scouts/i);
  assert.doesNotMatch(text, /\b[123]\. /, 'no "1. 2. 3." numbering of sections that may not all be there');
  assert.match(text, /Menu & Website Check/i);
  assert.match(text, /Been here\? Tell us/);
  assert.equal(await page.getByRole('button', { name: /Tell us what you saw/ }).count(), 1);
  await context.close();
});

test('the evidence quote links to the exact page or PDF it was read from', { skip: skip() }, async () => {
  const { page, context } = await open({ viewport: { width: 1440, height: 900 } });
  for (const [name, hrefPart] of [["Kennedy's Irish Pub", '26_Drinks_Menu.pdf'], ['Stars and Stripes Oerlikon', 'getrankekarte']]) {
    await openVenue(page, name);
    const link = page.locator('.detail-drawer a', { hasText: /page we read/i });
    assert.equal(await link.count(), 1, `${name}: a "page we read" link`);
    assert.match(await link.getAttribute('href'), new RegExp(hrefPart));
    assert.equal(await link.getAttribute('target'), '_blank');
    assert.match(await link.getAttribute('rel'), /noopener/);
    assert.match(await link.getAttribute('rel'), /noreferrer/);
    await page.locator('.drawer-close').click();
    await page.waitForTimeout(300);
  }
  await context.close();
});

test('a venue with no evidence has no "page we read" link', { skip: skip() }, async () => {
  const { page, context } = await open({ viewport: { width: 1440, height: 900 } });
  await page.getByRole('button', { name: /^Show All$/ }).first().click();
  await page.waitForTimeout(600);
  const card = page.locator('.venue-card', { hasText: /No Guinness found/ }).first();
  assert.equal(await card.count(), 1, 'there is a venue without evidence');
  await card.click();
  await page.waitForSelector('.detail-drawer');
  assert.equal(await page.locator('.detail-drawer a', { hasText: /page we read/i }).count(), 0);
  await context.close();
});

for (const width of [390, 360]) {
  test(`phone ${width} px: the search hint is not cut off`, { skip: skip() }, async () => {
    const { page, context } = await open({ ...pw.devices['iPhone 13'], viewport: { width, height: 800 } });
    const m = await page.$eval('input.stout-input', (el) => {
      const cs = getComputedStyle(el);
      const ctx = document.createElement('canvas').getContext('2d');
      ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
      return { text: el.placeholder, textWidth: ctx.measureText(el.placeholder).width, room: el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), inputWidth: el.clientWidth };
    });
    // The cause of a tight hint: the search box was only ~250 px wide on every phone (an inline align-items: center beat the stylesheet's stretch).
    assert.ok(m.inputWidth >= width - 80, `the search box spans the phone: ${m.inputWidth} px of ${width} px`);
    assert.ok(m.textWidth <= m.room, `"${m.text}" is ${Math.round(m.textWidth)} px in ${Math.round(m.room)} px`);
    await context.close();
  });
}

for (const [width, maxRows] of [[1920, 2], [1440, 2], [1280, 2], [1024, 3]]) {
  test(`desktop ${width} px: the filter rows take at most ${maxRows} lines`, { skip: skip() }, async () => {
    const { page, context } = await open({ viewport: { width, height: 900 } });
    const rows = await page.$$eval('.toolbar-strip > .pill-group', (groups) => new Set(groups.map((g) => Math.round(g.getBoundingClientRect().top))).size);
    assert.ok(rows <= maxRows, `${rows} rows at ${width} px`);
    await context.close();
  });
}
