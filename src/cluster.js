// Groups nearby venues into one numbered marker at country and region zoom, so 300 overlapping pins do not hide each other.
// Pure functions (no browser APIs), unit-tested in tests/js/cluster.test.js.
import { statusRank } from './order.js';

/** From this zoom on (about 250 m per grid cell) every venue is drawn on its own. */
export const CLUSTER_MAX_ZOOM = 15;
/** Size of a grid cell in screen pixels: more than the biggest cluster marker (58 px), so pins in different cells rarely overlap much. */
export const CLUSTER_CELL_PX = 66;

const isCoord = (v) => Number.isFinite(v?.lat) && Number.isFinite(v?.lng);

// Web Mercator pixel position of a point at a zoom (the same maths the map uses), so "56 px apart" means 56 px on screen.
function project(lat, lng, zoom) {
  const scale = 256 * 2 ** zoom;
  const s = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180);
  return { x: ((lng + 180) / 360) * scale, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * scale };
}

const bestStatus = (members) => members.reduce((best, m) => (statusRank(m) < statusRank(best) ? m : best), members[0]).guinnessSummary?.status || 'unverified';

/**
 * Cluster venues by a grid whose cells are ``cellPx`` screen pixels at ``zoom``. Returns a list of
 * ``{ type: 'venue', venue }`` and ``{ type: 'cluster', lat, lng, count, status, venues }`` (cluster at the members' average
 * position, status of its best-evidenced member). Venues in ``keepSingle`` (ids) are never clustered; venues without coordinates
 * are left out. Cells nest as the zoom grows, so zooming in only ever splits clusters. The input is not modified.
 */
export function clusterVenues(venues, zoom, { cellPx = CLUSTER_CELL_PX, keepSingle = new Set(), maxZoom = CLUSTER_MAX_ZOOM } = {}) {
  const usable = (venues || []).filter(isCoord);
  if (zoom >= maxZoom) return usable.map((venue) => ({ type: 'venue', venue }));
  const cells = new Map();
  const singles = [];
  for (const venue of usable) {
    if (keepSingle.has(venue.id)) {
      singles.push({ type: 'venue', venue });
      continue;
    }
    const { x, y } = project(venue.lat, venue.lng, zoom);
    const key = `${Math.floor(x / cellPx)}:${Math.floor(y / cellPx)}`;
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(venue);
  }
  const out = [...cells.entries()]
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([, members]) =>
      members.length === 1
        ? { type: 'venue', venue: members[0] }
        : {
            type: 'cluster',
            lat: members.reduce((sum, m) => sum + m.lat, 0) / members.length,
            lng: members.reduce((sum, m) => sum + m.lng, 0) / members.length,
            count: members.length,
            status: bestStatus(members),
            venues: members,
          }
    );
  return [...out, ...singles];
}
