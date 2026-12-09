// The header's city buttons in the built React app (real Leaflet). Owner review of 2026-12: at 1440 px only "All Switzerland", "Zurich", "Geneva"
// and part of "Lausanne" showed; the search box covered the rest, so Basel, Bern, Lucerne, St. Gallen and the Alps could not be reached.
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
  await page.waitForSelector('.city-pills .filter-pill', { timeout: 20000 });
  await page.waitForTimeout(500);
  return { page, context };
}

// For every button in the city row: is it fully on screen, and is it the thing at its own centre (not covered by the search box)?
const audit = (page) =>
  page.evaluate(() => {
    const row = document.querySelector('.city-pills');
    const pills = [...row.querySelectorAll('.filter-pill')];
    const search = document.querySelector('.header-search input, .top-header input[type=text]');
    const sr = search.getBoundingClientRect();
    return {
      count: pills.length,
      names: pills.map((p) => p.textContent.trim()),
      overflowing: row.scrollWidth > row.clientWidth + 1,
      offscreen: pills.filter((p) => { const r = p.getBoundingClientRect(); return r.left < 0 || r.right > innerWidth; }).map((p) => p.textContent.trim()),
      covered: pills.filter((p) => { const r = p.getBoundingClientRect(); const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !(el && p.contains(el)); }).map((p) => p.textContent.trim()),
      overlapsSearch: pills.filter((p) => { const r = p.getBoundingClientRect(); return r.left < sr.right && r.right > sr.left && r.top < sr.bottom && r.bottom > sr.top; }).map((p) => p.textContent.trim()),
      searchVisible: sr.width > 150 && sr.left >= 0 && sr.right <= innerWidth,
      headerBottom: document.querySelector('.top-header').getBoundingClientRect().bottom,
    };
  });

for (const width of [1920, 1440, 1280, 1024, 800]) {
  test(`desktop ${width} px: every city button (and Near Me) is fully visible and none is covered by the search box`, { skip: skip() }, async () => {
    const { page, context } = await open({ viewport: { width, height: 800 } });
    const a = await audit(page);
    assert.ok(a.count >= 9, `the city buttons: ${a.names}`);
    assert.equal(a.overflowing, false, 'nothing is hidden by sideways scrolling');
    assert.deepEqual(a.offscreen, [], 'no button runs off the screen');
    assert.deepEqual(a.covered, [], 'no button is covered by something else');
    assert.deepEqual(a.overlapsSearch, [], 'the search box does not sit on a button');
    assert.ok(a.searchVisible, 'the search box stays usable');
    assert.ok(a.headerBottom < 230, `the header stays compact: ${Math.round(a.headerBottom)} px`);
    // A hidden city must be reachable: click the last button of the row and the map moves there.
    const last = page.locator('.city-pills .filter-pill', { hasText: /Alps/ });
    await last.click();
    await page.waitForTimeout(400);
    assert.ok(await last.evaluate((el) => el.classList.contains('active')), 'the Alps button can be pressed');
    await context.close();
  });
}

test('phone: the city row is still one swipeable line (no wrapping), as before', { skip: skip() }, async () => {
  const { page, context } = await open({ ...pw.devices['iPhone 13'] });
  const m = await page.$eval('.city-pills', (row) => ({ scrolls: row.scrollWidth > row.clientWidth + 1, wrap: getComputedStyle(row).flexWrap, overflowX: getComputedStyle(row).overflowX }));
  assert.equal(m.scrolls, true);
  assert.equal(m.wrap, 'nowrap');
  assert.equal(m.overflowX, 'auto');
  await context.close();
});

// Owner review 2026-12-09: "the Near Me filter seems to not be next to All Switzerland". It was the LAST button of the city row, after
// Alps & Ticino: on a phone it sat ~1,400 px from the left of a 390 px screen (a swipe away, easy to miss), on desktop it wrapped to the end.
// It belongs right after "All Switzerland", the way you read the row: everywhere, near you, then each city.
const nearMeBesideAll = (page) =>
  page.evaluate(() => {
    const pills = [...document.querySelectorAll('.city-pills .filter-pill, .city-pills button')];
    const all = pills.find((p) => /All Switzerland/i.test(p.textContent));
    const near = pills.find((p) => /Near Me/i.test(p.textContent));
    const a = all.getBoundingClientRect();
    const n = near.getBoundingClientRect();
    return {
      order: pills.map((p) => p.textContent.trim()),
      nearIndexAfterAll: pills.indexOf(near) - pills.indexOf(all),
      sameLine: Math.abs(a.top - n.top) < 4,
      gap: Math.round(n.left - a.right),
      nearRight: Math.round(n.right),
      viewport: innerWidth,
    };
  });

for (const width of [1920, 1440, 1100, 820]) {
  test(`regression: desktop ${width} px: Near Me sits directly after All Switzerland on the same line`, { skip: skip() }, async () => {
    const { page, context } = await open({ viewport: { width, height: 800 } });
    const m = await nearMeBesideAll(page);
    assert.equal(m.nearIndexAfterAll, 1, `the order is ${m.order}`);
    assert.equal(m.sameLine, true, 'on the same line as All Switzerland');
    assert.ok(m.gap >= 0 && m.gap <= 16, `touching distance, not a row away: gap ${m.gap} px`);
    await context.close();
  });
}

test('regression: phone: Near Me is on screen at the start of the row, with no swiping', { skip: skip() }, async () => {
  const { page, context } = await open({ ...pw.devices['iPhone 13'] });
  const m = await nearMeBesideAll(page);
  assert.equal(m.nearIndexAfterAll, 1, `the order is ${m.order}`);
  assert.ok(m.nearRight <= m.viewport, `Near Me must be visible without scrolling: right edge ${m.nearRight} px of ${m.viewport}`);
  await context.close();
});

test('regression: standalone page: Near Me is the button right after All Switzerland too', { skip: skip() }, async () => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  await routeOffline(page);
  await page.goto(`${app.standalone}/`);
  await page.waitForSelector('.city-pills button', { timeout: 20000 });
  const m = await nearMeBesideAll(page);
  assert.equal(m.nearIndexAfterAll, 1, `the order is ${m.order}`);
  assert.equal(m.sameLine, true);
  await context.close();
});
