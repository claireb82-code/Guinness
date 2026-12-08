// Which parts of a venue's detail panel are worth showing. Pure functions (no browser APIs), unit-tested in tests/js/detailSections.test.js.
import { safeHttpUrl } from './safeUrl.js';

/** Google reviews: only when there is something to show. "0 Mentions" on every venue read as "checked, found nothing" when nothing was checked. */
export function showReviewSection(venue) {
  const check = venue?.reviewCheck;
  return (check?.mentionCount || 0) > 0 || (check?.excerpts?.length || 0) > 0;
}

/** "Confirmed by 0 scouts · Denied by 0" says nothing until somebody has reported. */
export function showCrowdCounts(venue) {
  const check = venue?.crowdCheck;
  return (check?.confirmedCount || 0) + (check?.deniedCount || 0) > 0;
}

/** The page or PDF the quoted evidence was read from (a safe http(s) link), or '' when there is no evidence quote. */
export function evidencePageUrl(venue) {
  return venue?.menuCheck?.foundOnMenu ? safeHttpUrl(venue?.menuUrl) : '';
}
