import test from 'node:test';
import assert from 'node:assert/strict';
import { distanceKm, formatDistance, nearby, nearest, locationErrorMessage, RADII_KM, DEFAULT_RADIUS_KM, formatRadius, inView } from '../../src/geo.js';

const ZURICH = { lat: 47.3769, lng: 8.5417 };
const BERN = { lat: 46.948, lng: 7.4474 };
const GENEVA = { lat: 46.2044, lng: 6.1432 };

test('distanceKm: known city pairs', () => {
  assert.ok(Math.abs(distanceKm(ZURICH, BERN) - 95.6) < 1.5, String(distanceKm(ZURICH, BERN)));
  assert.ok(Math.abs(distanceKm(ZURICH, GENEVA) - 224) < 3, String(distanceKm(ZURICH, GENEVA)));
  assert.ok(Math.abs(distanceKm({ lat: 0, lng: 0 }, { lat: 1, lng: 0 }) - 111.19) < 0.1);
});

test('distanceKm: zero, symmetric, and across the antimeridian', () => {
  assert.equal(distanceKm(ZURICH, ZURICH), 0);
  assert.equal(distanceKm(ZURICH, BERN), distanceKm(BERN, ZURICH));
  assert.ok(distanceKm({ lat: 0, lng: 179.5 }, { lat: 0, lng: -179.5 }) < 112, 'wraps around instead of going the long way');
  assert.ok(Math.abs(distanceKm({ lat: 0, lng: 0 }, { lat: 0, lng: 180 }) - 20015) < 20, 'half the globe');
});

test('distanceKm: missing or invalid coordinates give NaN, never a fake distance', () => {
  for (const bad of [null, undefined, {}, { lat: 47 }, { lat: 'x', lng: 8 }, { lat: NaN, lng: 8 }, { lat: Infinity, lng: 8 }]) {
    assert.ok(Number.isNaN(distanceKm(ZURICH, bad)), JSON.stringify(bad));
    assert.ok(Number.isNaN(distanceKm(bad, ZURICH)), JSON.stringify(bad));
  }
});

test('formatDistance', () => {
  assert.equal(formatDistance(0), '10 m');
  assert.equal(formatDistance(0.0004), '10 m');
  assert.equal(formatDistance(0.45), '450 m');
  assert.equal(formatDistance(0.456), '460 m');
  assert.equal(formatDistance(1), '1.0 km');
  assert.equal(formatDistance(1.24), '1.2 km');
  assert.equal(formatDistance(9.96), '10.0 km');
  assert.equal(formatDistance(12.4), '12 km');
  assert.equal(formatDistance(312.7), '313 km');
  for (const bad of [NaN, -1, undefined, null, Infinity]) assert.equal(formatDistance(bad), '', String(bad));
});

const venues = [
  { id: 'far', name: 'Far Pub', ...BERN },
  { id: 'near', name: 'Near Pub', lat: 47.3779, lng: 8.5427 },
  { id: 'mid', name: 'Mid Bar', lat: 47.4, lng: 8.6 },
  { id: 'tie-b', name: 'B Tie', lat: 47.39, lng: 8.55 },
  { id: 'tie-a', name: 'A Tie', lat: 47.39, lng: 8.55 },
  { id: 'nocoords', name: 'Nowhere' },
  { id: 'bad', name: 'Bad', lat: 'x', lng: 8 },
];

test('nearby: within the radius, nearest first, with distances, without mutating the input', () => {
  const copy = JSON.parse(JSON.stringify(venues));
  const out = nearby(venues, ZURICH, 10);
  assert.deepEqual(out.map((v) => v.id), ['near', 'tie-a', 'tie-b', 'mid']);
  assert.ok(out.every((v, i) => i === 0 || v.distanceKm >= out[i - 1].distanceKm));
  assert.ok(out.every((v) => v.distanceKm <= 10));
  assert.deepEqual(JSON.parse(JSON.stringify(venues)), copy);
  assert.equal('distanceKm' in venues[0], false);
});

test('nearby: the radius is inclusive, tighter radii give subsets, and bad input gives nothing', () => {
  const exact = distanceKm(ZURICH, venues[2]);
  assert.deepEqual(nearby([venues[2]], ZURICH, exact).map((v) => v.id), ['mid']);
  assert.deepEqual(nearby([venues[2]], ZURICH, exact - 0.001), []);
  const ids = (km) => nearby(venues, ZURICH, km).map((v) => v.id);
  assert.ok(ids(1).every((id) => ids(5).includes(id)) && ids(5).every((id) => ids(25).includes(id)));
  assert.equal(ids(0.01).length, 0);
  assert.deepEqual(nearby(venues, null, 5), []);
  assert.deepEqual(nearby(venues, { lat: NaN, lng: 1 }, 5), []);
  assert.deepEqual(nearby([], ZURICH, 5), []);
});

test('nearest', () => {
  const n = nearest(venues, ZURICH);
  assert.equal(n.id, 'near');
  assert.ok(n.distanceKm < 0.2);
  assert.equal(nearest(venues, null), null);
  assert.equal(nearest([{ id: 'x' }], ZURICH), null);
  assert.equal(nearest([], ZURICH), null);
});

test('radius options: sensible, ascending, and the default is one of them', () => {
  assert.deepEqual(RADII_KM, [...RADII_KM].sort((a, b) => a - b));
  assert.ok(RADII_KM.includes(DEFAULT_RADIUS_KM));
});

test('locationErrorMessage covers permission, timeout, unavailable and unsupported', () => {
  assert.match(locationErrorMessage({ code: 1 }), /permission was denied/i);
  assert.match(locationErrorMessage({ code: 3 }), /too long/i);
  assert.match(locationErrorMessage({ code: 2 }), /could not work out/i);
  assert.match(locationErrorMessage(new Error('unsupported')), /https/i);
  assert.match(locationErrorMessage(undefined), /https/i);
});

import { pickRadius, requestPosition, describeLocationAttempts } from '../../src/geo.js';
import { readNearMePref, writeNearMePref, NEAR_ME_PREF_KEY } from '../../src/nearMePref.js';

test('pickRadius: the smallest radius at or above the minimum that has a venue, else null', () => {
  const near = { lat: 47.3779, lng: 8.5403 };
  const at = (km) => ({ id: `v${km}`, lat: 47.3779 + km / 111.19, lng: 8.5403 }); // km due north
  assert.equal(pickRadius([at(2)], near), 5);
  assert.equal(pickRadius([at(7)], near), 10);
  assert.equal(pickRadius([at(20)], near), 25);
  assert.equal(pickRadius([at(40)], near), null, 'nothing within 25 km: do not start on an empty list');
  assert.equal(pickRadius([at(0.5)], near, 1), 1, 'a saved smaller radius is respected when it has results');
  assert.equal(pickRadius([at(2)], near, 1), 5, '...and widened when it has none');
  assert.equal(pickRadius([at(2)], near, 10), 10, 'never narrower than the minimum');
  assert.equal(pickRadius([], near), null);
  assert.equal(pickRadius([at(2)], null), null);
  assert.equal(pickRadius([{ id: 'x' }], near), null, 'venues without coordinates never count');
});

function fakeStorage(initial) {
  const data = { ...initial };
  return { data, getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v); } };
}

test('near-me preference: round trip, and only well-formed values survive', () => {
  const s = fakeStorage();
  assert.deepEqual(readNearMePref(s), {});
  assert.equal(writeNearMePref(s, { mode: 'on', km: 10 }), true);
  assert.deepEqual(readNearMePref(s), { mode: 'on', km: 10 });
  assert.deepEqual(readNearMePref(fakeStorage({ [NEAR_ME_PREF_KEY]: '{"mode":"off","km":3,"evil":"x"}' })), { mode: 'off' }, 'unknown radius and fields are dropped');
  for (const junk of ['{nope', 'null', '5', '"on"', '[]', '{"mode":"maybe"}']) {
    assert.deepEqual(readNearMePref(fakeStorage({ [NEAR_ME_PREF_KEY]: junk })), {}, junk);
  }
});

test('near-me preference: broken or blocked storage never throws', () => {
  const blocked = { getItem() { throw new Error('SecurityError'); }, setItem() { throw new Error('QuotaExceededError'); } };
  assert.deepEqual(readNearMePref(blocked), {});
  assert.equal(writeNearMePref(blocked, { mode: 'off' }), false);
  assert.deepEqual(readNearMePref(undefined), {});
});

test('the default Near me radius is 500 m, the smallest option', () => {
  assert.equal(DEFAULT_RADIUS_KM, 0.5);
  assert.equal(RADII_KM[0], DEFAULT_RADIUS_KM);
});

test('formatRadius: metres below 1 km, kilometres from there', () => {
  assert.equal(formatRadius(0.5), '500 m');
  assert.equal(formatRadius(1), '1 km');
  assert.equal(formatRadius(25), '25 km');
});

test('pickRadius starts at 500 m by default and widens step by step', () => {
  const near = { lat: 47.3779, lng: 8.5403 };
  const at = (km) => ({ id: `v${km}`, lat: 47.3779 + km / 111.19, lng: 8.5403 });
  assert.equal(pickRadius([at(0.3)], near), 0.5);
  assert.equal(pickRadius([at(0.7)], near), 1);
  assert.equal(pickRadius([at(0.3), at(7)], near, 1), 1);
});

test('inView: a venue is in view when it is inside the map bounds; no view means no restriction', () => {
  const view = { north: 47.40, south: 47.36, east: 8.56, west: 8.52 };
  assert.equal(inView({ lat: 47.38, lng: 8.54 }, view), true);
  assert.equal(inView({ lat: 47.40, lng: 8.56 }, view), true, 'the edge counts');
  for (const out of [{ lat: 47.41, lng: 8.54 }, { lat: 47.35, lng: 8.54 }, { lat: 47.38, lng: 8.57 }, { lat: 47.38, lng: 8.51 }]) assert.equal(inView(out, view), false, JSON.stringify(out));
  assert.equal(inView({ lat: 1, lng: 2 }, null), true);
  assert.equal(inView({ lat: 1, lng: 2 }, undefined), true);
  assert.equal(inView({ id: 'x' }, view), false, 'a venue without coordinates is never in view');
});

test('there is a 2 km step, so a nearest venue just over 1 km does not jump to 5 km (Davos)', () => {
  assert.deepEqual(RADII_KM, [0.5, 1, 2, 5, 10, 25]);
  const home = { lat: 46.8027, lng: 9.836 };
  const at = (km) => ({ id: `v${km}`, lat: home.lat + km / 111.19, lng: home.lng });
  assert.equal(pickRadius([at(1.012)], home), 2);
});


// ---- Asking the browser for the position (owner report 2026-12-10: desktop Chrome says "took too long" although Google Maps finds
// the same laptop at once. getCurrentPosition alone can time out where a listener that keeps waiting succeeds.)
const POS = { coords: { latitude: 47.37, longitude: 8.54 } };
function fakeGeo({ current, watch } = {}) {
  const log = { current: [], watch: [], cleared: [] };
  return {
    log,
    getCurrentPosition(ok, err, opts) { log.current.push(opts); queueMicrotask(() => (current.ok ? ok(POS) : err(current))); },
    watchPosition(ok, err, opts) { log.watch.push(opts); queueMicrotask(() => (watch.ok ? ok(POS) : err(watch))); return 7; },
    clearWatch(id) { log.cleared.push(id); },
  };
}

test('requestPosition: a normal answer needs no second try', async () => {
  const geo = fakeGeo({ current: { ok: true }, watch: { code: 3 } });
  const r = await requestPosition(geo);
  assert.equal(r.pos, POS);
  assert.equal(geo.log.watch.length, 0);
  assert.equal(geo.log.current[0].enableHighAccuracy, false);
  assert.ok(geo.log.current[0].maximumAge >= 300000, 'a recent cached fix is accepted');
});

test('regression: when getCurrentPosition times out, a listener that keeps waiting is tried and its answer is used', async () => {
  const geo = fakeGeo({ current: { code: 3, message: 'Timeout expired' }, watch: { ok: true } });
  const r = await requestPosition(geo);
  assert.equal(r.pos, POS);
  assert.equal(geo.log.watch.length, 1);
  assert.ok(geo.log.watch[0].timeout >= 15000, 'the second try waits a good while');
  assert.deepEqual(geo.log.cleared, [7], 'the listener is always stopped (it would drain the battery)');
});

test('requestPosition: "position unavailable" is retried the same way', async () => {
  const geo = fakeGeo({ current: { code: 2, message: 'kCLErrorLocationUnknown' }, watch: { ok: true } });
  assert.equal((await requestPosition(geo)).pos, POS);
});

test('requestPosition: a refusal is final (no second try, nothing to wait for)', async () => {
  const geo = fakeGeo({ current: { code: 1, message: 'User denied Geolocation' }, watch: { ok: true } });
  await assert.rejects(requestPosition(geo), (e) => e.code === 1);
  assert.equal(geo.log.watch.length, 0);
});

test('requestPosition: when both tries fail the error keeps the last code and what each try said', async () => {
  const geo = fakeGeo({ current: { code: 3, message: 'Timeout expired' }, watch: { code: 2, message: 'Network location provider returned error code 403' } });
  await assert.rejects(requestPosition(geo), (e) => {
    assert.equal(e.code, 2);
    assert.equal(e.attempts.length, 2);
    return true;
  });
  assert.deepEqual(geo.log.cleared, [7]);
});

test('requestPosition: no geolocation at all is reported as unsupported', async () => {
  await assert.rejects(requestPosition(undefined), (e) => e.message === 'unsupported');
});

test('describeLocationAttempts says what each try returned, in words a person can pass on', () => {
  const text = describeLocationAttempts({
    attempts: [
      { method: 'getCurrentPosition', code: 3, message: 'Timeout expired', ms: 8012 },
      { method: 'watchPosition', code: 2, message: 'Network location provider returned error code 403', ms: 410 },
    ],
  }, { permission: 'granted', visibility: 'visible' });
  for (const needle of ['getCurrentPosition', 'timed out', '8.0 s', 'watchPosition', 'unavailable', '403', 'permission: granted', 'tab: visible']) {
    assert.ok(text.includes(needle), `${needle} in: ${text}`);
  }
  assert.equal(describeLocationAttempts({}, {}), '', 'nothing to say, nothing shown');
});
