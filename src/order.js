// The order of the venue list. Pure functions (no browser APIs), unit-tested in tests/js/order.test.js.
import { distanceKm } from './geo.js';

// Confirmed on tap first, then cans or bottles, then Possible, then "No Guinness found", then "Not checked yet".
const RANK = { confirmed_draught: 0, cans_or_bottles: 1, likely_serves: 2, no_guinness: 3, unverified: 4 };

export function statusRank(venue) {
  const rank = RANK[venue?.guinnessSummary?.status];
  return rank === undefined ? RANK.unverified : rank;
}

/**
 * The list a visitor reads: the best-evidenced venues first, and inside each status the one nearest the centre of the map first
 * (ties by name; venues without coordinates last). Without a centre the given order is kept inside a status. Returns a new array.
 */
export function orderVenues(venues, centre) {
  const rows = (venues || []).map((venue, index) => ({ venue, index, rank: statusRank(venue), d: centre ? distanceKm(centre, venue) : NaN }));
  rows.sort((a, b) => {
    if (a.rank !== b.rank) return a.rank - b.rank;
    if (centre) {
      const an = Number.isNaN(a.d);
      const bn = Number.isNaN(b.d);
      if (an !== bn) return an ? 1 : -1;
      if (!an && a.d !== b.d) return a.d - b.d;
      const byName = String(a.venue.name ?? '').localeCompare(String(b.venue.name ?? ''));
      if (byName) return byName;
    }
    return a.index - b.index;
  });
  return rows.map((r) => r.venue);
}
