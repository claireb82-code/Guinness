import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const root = new URL('../../', import.meta.url);
const read = (p) => fs.readFileSync(new URL(p, root), 'utf8');
const html = read('index.html');
const pngSize = (p) => {
  const b = fs.readFileSync(new URL(p, root));
  assert.equal(b.subarray(1, 4).toString(), 'PNG', `${p} is a PNG`);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
};

test('the page describes itself (search results and link previews)', () => {
  const desc = html.match(/<meta\s+name="description"\s+content="([^"]+)"/)?.[1] || '';
  assert.ok(desc.length >= 70 && desc.length <= 170, `description is ${desc.length} characters: ${desc}`);
  assert.match(desc, /Guinness/);
  assert.match(desc, /Switzerland/);
  for (const prop of ['og:title', 'og:description', 'og:type']) assert.match(html, new RegExp(`<meta property="${prop}"`), prop);
});

test('the page can be installed: manifest, icons and the colours agree', () => {
  assert.match(html, /<link rel="manifest" href="\/manifest\.webmanifest"/);
  assert.match(html, /<link rel="apple-touch-icon" href="\/apple-touch-icon\.png"/);
  const manifest = JSON.parse(read('public/manifest.webmanifest'));
  assert.equal(manifest.name, 'Guinness Guide — Switzerland');
  assert.ok(manifest.short_name.length <= 12, manifest.short_name);
  assert.equal(manifest.start_url, '/');
  assert.equal(manifest.display, 'standalone');
  const theme = html.match(/<meta name="theme-color" content="(#[0-9a-f]{6})"/i)?.[1];
  assert.equal(manifest.theme_color, theme, 'the manifest and the page agree on the theme colour');
  assert.equal(manifest.background_color, theme);
  const sizes = Object.fromEntries(manifest.icons.map((i) => [i.sizes, i.src]));
  assert.ok(sizes['192x192'] && sizes['512x512'], 'a 192 and a 512 px icon (what browsers need to offer the install)');
  assert.deepEqual(pngSize(`public${sizes['192x192']}`), [192, 192]);
  assert.deepEqual(pngSize(`public${sizes['512x512']}`), [512, 512]);
  assert.deepEqual(pngSize('public/apple-touch-icon.png'), [180, 180]);
});

test('Leaflet is part of the build, not loaded from a CDN at run time (regression: if unpkg is slow or blocked the map is blank, with no message)', () => {
  assert.doesNotMatch(html, /unpkg\.com/);
  const main = read('src/main.jsx');
  assert.match(main, /leaflet-global/);
  const global = read('src/leaflet-global.js');
  assert.match(global, /from 'leaflet'/);
  assert.match(global, /leaflet\/dist\/leaflet\.css/);
  assert.match(global, /window\.L\s*=/);
  assert.ok(main.indexOf('leaflet-global') < main.indexOf("./App.jsx"), 'Leaflet is set up before the app runs');
  const pkg = JSON.parse(read('package.json'));
  assert.ok(pkg.dependencies?.leaflet, 'leaflet is a runtime dependency, not only a dev one');
});
