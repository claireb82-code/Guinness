import test from 'node:test';
import assert from 'node:assert/strict';
import { statusRank, orderVenues } from '../../src/order.js';

const v = (id, status, lat, lng, name = id) => ({ id, name, lat, lng, guinnessSummary: { status } });
const CENTRE = { lat: 47.3769, lng: 8.5417 };

test('statusRank: confirmed on tap, then cans or bottles, then possible, then no Guinness, then not checked', () => {
  assert.deepEqual(
    ['confirmed_draught', 'cans_or_bottles', 'likely_serves', 'no_guinness', 'unverified'].map((s) => statusRank({ guinnessSummary: { status: s } })),
    [0, 1, 2, 3, 4]
  );
  for (const odd of [{}, { guinnessSummary: {} }, { guinnessSummary: { status: 'nonsense' } }, null, undefined]) assert.equal(statusRank(odd), 4, JSON.stringify(odd));
});

test('orderVenues: Confirmed before Possible, whatever the distance (regression: a Possible venue was the first card on the phone)', () => {
  const near = v('near-possible', 'likely_serves', 47.377, 8.542);
  const far = v('far-confirmed', 'confirmed_draught', 46.2, 6.14);
  const mid = v('mid-cans', 'cans_or_bottles', 46.95, 7.45);
  assert.deepEqual(orderVenues([near, mid, far], CENTRE).map((x) => x.id), ['far-confirmed', 'mid-cans', 'near-possible']);
});

test('orderVenues: inside one status the nearest to the map centre comes first, ties by name', () => {
  const list = [v('c', 'confirmed_draught', 47.5, 8.6, 'C'), v('b', 'confirmed_draught', 47.378, 8.542, 'B'), v('a', 'confirmed_draught', 47.378, 8.542, 'A'), v('d', 'confirmed_draught', 47.4, 8.55, 'D')];
  assert.deepEqual(orderVenues(list, CENTRE).map((x) => x.id), ['a', 'b', 'd', 'c']);
});

test('orderVenues: venues without coordinates go last in their status; no centre keeps the given order inside a status; the input is not changed', () => {
  const list = [v('x', 'confirmed_draught', undefined, undefined), v('y', 'confirmed_draught', 47.4, 8.5), v('p2', 'likely_serves', 47.4, 8.5), v('p1', 'likely_serves', 47.38, 8.54)];
  const copy = structuredClone(list);
  assert.deepEqual(orderVenues(list, CENTRE).map((x) => x.id), ['y', 'x', 'p1', 'p2']);
  assert.deepEqual(orderVenues(list, null).map((x) => x.id), ['x', 'y', 'p2', 'p1']);
  assert.deepEqual(list, copy);
});
