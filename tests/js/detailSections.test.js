import test from 'node:test';
import assert from 'node:assert/strict';
import { showReviewSection, showCrowdCounts, evidencePageUrl } from '../../src/detailSections.js';

test('the Google reviews section is only shown when there is something to show (regression: "0 Mentions" on every venue read as "checked, nothing found")', () => {
  for (const venue of [undefined, {}, { reviewCheck: {} }, { reviewCheck: { mentionCount: 0, excerpts: [] } }, { reviewCheck: { mentionCount: 0, sentiment: 'none' } }]) {
    assert.equal(showReviewSection(venue), false, JSON.stringify(venue));
  }
  assert.equal(showReviewSection({ reviewCheck: { mentionCount: 3, excerpts: [] } }), true);
  assert.equal(showReviewSection({ reviewCheck: { mentionCount: 0, excerpts: [{ text: 'x' }] } }), true);
});

test('"Confirmed by 0 scouts · Denied by 0" is only shown once somebody has reported', () => {
  for (const venue of [undefined, {}, { crowdCheck: {} }, { crowdCheck: { confirmedCount: 0, deniedCount: 0 } }]) assert.equal(showCrowdCounts(venue), false, JSON.stringify(venue));
  assert.equal(showCrowdCounts({ crowdCheck: { confirmedCount: 1, deniedCount: 0 } }), true);
  assert.equal(showCrowdCounts({ crowdCheck: { confirmedCount: 0, deniedCount: 2 } }), true);
});

test('evidencePageUrl: the page or PDF the quoted evidence was read from, only when there is evidence and only as a safe http(s) link', () => {
  const found = (menuUrl) => ({ menuUrl, menuCheck: { foundOnMenu: true } });
  assert.equal(evidencePageUrl(found('https://www.kennedys.ch/wp-content/uploads/2026/01/26_Drinks_Menu.pdf')), 'https://www.kennedys.ch/wp-content/uploads/2026/01/26_Drinks_Menu.pdf');
  assert.equal(evidencePageUrl(found('https://www.starsandstripes.ch/de/filefly/api?action=stream&path=%2Fpdfs%2Fx.pdf')), 'https://www.starsandstripes.ch/de/filefly/api?action=stream&path=%2Fpdfs%2Fx.pdf');
  assert.equal(evidencePageUrl({ menuUrl: 'https://x.example/menu', menuCheck: { foundOnMenu: false } }), '', 'no evidence, no "page we read"');
  for (const bad of ['javascript:alert(1)', 'data:text/html,x', '', undefined, null]) assert.equal(evidencePageUrl(found(bad)), '', String(bad));
  assert.equal(evidencePageUrl(undefined), '');
});
