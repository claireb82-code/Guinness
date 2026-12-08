import test from 'node:test';
import assert from 'node:assert/strict';
import { clusterVenues, CLUSTER_MAX_ZOOM } from '../../src/cluster.js';

const v = (id, status, lat, lng) => ({ id, name: id, lat, lng, guinnessSummary: { status } });
const ZURICH = [47.3769, 8.5417];

test('two venues a few metres apart become one cluster at country zoom; far apart ones stay single', () => {
  const list = [v('a', 'confirmed_draught', ...ZURICH), v('b', 'likely_serves', 47.37695, 8.54175), v('geneva', 'confirmed_draught', 46.2044, 6.1432)];
  const out = clusterVenues(list, 8);
  assert.equal(out.length, 2);
  const cluster = out.find((x) => x.type === 'cluster');
  assert.equal(cluster.count, 2);
  assert.deepEqual(cluster.venues.map((x) => x.id).sort(), ['a', 'b']);
  assert.equal(out.find((x) => x.type === 'venue').venue.id, 'geneva');
});

test('a cluster sits at the average position and takes the best status of its members', () => {
  const out = clusterVenues([v('a', 'likely_serves', 47.0, 8.0), v('b', 'cans_or_bottles', 47.002, 8.002), v('c', 'no_guinness', 47.001, 8.001)], 7);
  assert.equal(out.length, 1);
  assert.equal(out[0].status, 'cans_or_bottles');
  assert.ok(Math.abs(out[0].lat - 47.001) < 1e-9 && Math.abs(out[0].lng - 8.001) < 1e-9);
  assert.equal(out[0].count, 3);
});

test('zooming in splits clusters, and at the closest zoom every venue is single', () => {
  const list = [v('a', 'confirmed_draught', ...ZURICH), v('b', 'confirmed_draught', 47.3779, 8.5427), v('c', 'confirmed_draught', 47.39, 8.55)];
  const counts = [6, 10, 13, CLUSTER_MAX_ZOOM + 1].map((z) => clusterVenues(list, z).length);
  assert.ok(counts.every((n, i) => i === 0 || n >= counts[i - 1]), counts.join(','));
  assert.equal(counts[0], 1, 'one blob at country zoom');
  assert.equal(counts[3], 3, 'all single when zoomed in');
  assert.equal(clusterVenues([v('a', 'confirmed_draught', 1, 1), v('b', 'confirmed_draught', 1, 1)], CLUSTER_MAX_ZOOM + 2).length, 2, 'even two at the same spot are drawn separately');
});

test('the selected venue is always drawn on its own; invalid coordinates are ignored; the input is not changed; no venue is lost or doubled', () => {
  const list = [v('a', 'confirmed_draught', ...ZURICH), v('sel', 'confirmed_draught', 47.37695, 8.54175), v('c', 'likely_serves', 47.3771, 8.5419), v('nocoords', 'confirmed_draught'), { id: 'bad', lat: 'x', lng: 8 }];
  const copy = structuredClone(list);
  const out = clusterVenues(list, 8, { keepSingle: new Set(['sel']) });
  assert.deepEqual(list, copy);
  assert.ok(out.some((x) => x.type === 'venue' && x.venue.id === 'sel'));
  const ids = out.flatMap((x) => (x.type === 'venue' ? [x.venue.id] : x.venues.map((m) => m.id))).sort();
  assert.deepEqual(ids, ['a', 'c', 'sel']);
  assert.deepEqual(clusterVenues([], 8), []);
  assert.deepEqual(clusterVenues(null, 8), []);
});

test('the same clusters come out whatever the order of the input', () => {
  const list = Array.from({ length: 60 }, (_, i) => v(`v${i}`, i % 2 ? 'confirmed_draught' : 'likely_serves', 46.5 + (i % 10) * 0.05, 7 + Math.floor(i / 10) * 0.2));
  const key = (out) => out.map((x) => (x.type === 'venue' ? x.venue.id : x.venues.map((m) => m.id).sort().join('+'))).sort();
  assert.deepEqual(key(clusterVenues(list, 8)), key(clusterVenues([...list].reverse(), 8)));
  assert.deepEqual(clusterVenues(list, 8), clusterVenues(list, 8));
});
