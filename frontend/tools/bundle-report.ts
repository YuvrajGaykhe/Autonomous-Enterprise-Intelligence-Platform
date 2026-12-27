/**
 * `npm run build`'s budget report (spec §9.10, §13): every emitted asset with its raw and gzip size,
 * against its budgets. Exit status 1 means a budget was exceeded.
 *
 * - Initial JavaScript: what `index.html` loads, which is all Classic view loads but for the lazily
 *   loaded panels. ≤ 250 KB gzip.
 * - The account panel and the War Room: each its own chunk, which either view downloads when the
 *   panel is first opened, with any chunk the two share. ≤ 50 KB gzip each.
 * - The world chunk: every other script `index.html` does not load, which only the office imports
 *   lazily. ≤ 900 KB gzip.
 * - World assets: models and textures under `public/models/`. ≤ 5 MB. The F3 world is procedural,
 *   so there are none.
 */

import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

const DIST = fileURLToPath(new URL('../dist/', import.meta.url));
const MODELS = fileURLToPath(new URL('../public/models/', import.meta.url));
const INITIAL_JS_BUDGET = 250 * 1024;
const PANEL_CHUNK_BUDGET = 50 * 1024;
const WORLD_CHUNK_BUDGET = 900 * 1024;
const WORLD_ASSETS_BUDGET = 5 * 1024 * 1024;

const kilobytes = (bytes: number) => `${(bytes / 1024).toFixed(1)} KB`;

function gzipped(path: string): number {
  return gzipSync(readFileSync(path), { level: 9 }).length;
}

const html = readFileSync(`${DIST}index.html`, 'utf8');
const initial = new Set(
  [...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)].map((match) => match[1] ?? ''),
);

const rows = readdirSync(`${DIST}assets`)
  .filter((name) => !name.endsWith('.map'))
  .sort()
  .map((name) => {
    const path = `${DIST}assets/${name}`;
    const raw = readFileSync(path).length;
    return { name: `assets/${name}`, raw, gzip: gzipped(path) };
  });

/** Every lazily loaded panel: its file's name, and what the report calls it. */
const LAZY_PANELS = [
  ['AccountPanel', 'account panel'],
  ['WarRoomPanel', 'war room panel'],
] as const;
const chunkOf = (file: string, name: string) =>
  new RegExp(`^assets/${file}-[^/]+\\.js$`).test(name);
const isPanel = (name: string) => LAZY_PANELS.some(([file]) => chunkOf(file, name));

/** The lazy scripts that arrive with a chunk: itself and all it imports that is not loaded yet. */
function arrivesWith(name: string, found = new Set<string>()): Set<string> {
  if (initial.has(name) || found.has(name)) return found;
  found.add(name);
  // Static imports only: a dynamic one is `import(…)`.
  const code = readFileSync(`${DIST}${name}`, 'utf8');
  for (const [, file] of code.matchAll(/\b(?:from|import)\s*["'`]\.\/([^"'`]+\.js)["'`]/g))
    arrivesWith(`assets/${file}`, found);
  return found;
}
const gzipOf = (names: ReadonlySet<string>) =>
  rows.filter((row) => names.has(row.name)).reduce((sum, row) => sum + row.gzip, 0);
const withPanels = new Set(
  rows.filter((row) => isPanel(row.name)).flatMap((row) => [...arrivesWith(row.name)]),
);
const isFont = (name: string) => /\.(?:woff2?|ttf|otf)$/.test(name);
const line = (name: string, raw: number, gzip: number, mark = '') =>
  process.stdout.write(
    `[bundle] ${name.padEnd(40)} ${kilobytes(raw).padStart(10)} ${kilobytes(gzip).padStart(10)}${mark}\n`,
  );

process.stdout.write(
  `\n[bundle] ${'asset'.padEnd(40)} ${'raw'.padStart(10)} ${'gzip'.padStart(10)}\n`,
);
for (const row of rows.filter((item) => !isFont(item.name))) {
  const mark = initial.has(row.name)
    ? ' (initial)'
    : withPanels.has(row.name)
      ? ' (panel, lazy)'
      : row.name.endsWith('.js')
        ? ' (world, lazy)'
        : '';
  line(row.name, row.raw, row.gzip, mark);
}
const fonts = rows.filter((item) => isFont(item.name));
line(
  `${fonts.length} font files (loaded on use)`,
  fonts.reduce((sum, row) => sum + row.raw, 0),
  fonts.reduce((sum, row) => sum + row.gzip, 0),
);

const initialGzip = gzipOf(initial);
const panels = LAZY_PANELS.map(([file, label]) => {
  const [chunk, ...more] = rows.filter((row) => chunkOf(file, row.name));
  // A renamed or merged panel chunk must not pass unmeasured.
  if (chunk === undefined || more.length > 0) {
    throw new Error(
      `expected one ${file} chunk, found ${chunk === undefined ? 0 : more.length + 1}`,
    );
  }
  return [`${label} chunk`, gzipOf(arrivesWith(chunk.name)), PANEL_CHUNK_BUDGET, 'gzip'] as const;
});
// Nor may another lazily loaded panel: add it to `LAZY_PANELS`.
const unbudgeted = rows.filter(
  (row) => /^assets\/\w*Panel-[^/]+\.js$/.test(row.name) && !isPanel(row.name),
);
if (unbudgeted.length > 0) {
  throw new Error(`a panel chunk with no budget: ${unbudgeted.map((row) => row.name).join(', ')}`);
}
const worldGzip = gzipOf(
  new Set(
    rows
      .filter((row) => row.name.endsWith('.js') && !withPanels.has(row.name))
      .flatMap((row) => [...arrivesWith(row.name)]),
  ),
);
const worldAssets = existsSync(MODELS)
  ? readdirSync(MODELS).reduce((sum, name) => sum + statSync(`${MODELS}${name}`).size, 0)
  : 0;

const budgets = [
  ['initial JavaScript', initialGzip, INITIAL_JS_BUDGET, 'gzip'],
  ...panels,
  ['world chunk', worldGzip, WORLD_CHUNK_BUDGET, 'gzip'],
  ['world assets', worldAssets, WORLD_ASSETS_BUDGET, 'raw'],
] as const;
let withinBudget = true;
for (const [label, size, budget, measure] of budgets) {
  const within = size <= budget;
  withinBudget &&= within;
  process.stdout.write(
    `[bundle] ${label}: ${kilobytes(size)} ${measure} of ${kilobytes(budget)} ` +
      `(${within ? 'within' : 'OVER'} budget)\n`,
  );
}
process.exit(withinBudget ? 0 : 1);
