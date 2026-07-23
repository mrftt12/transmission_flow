import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const root = resolve(import.meta.dirname, '..');
const outputPath = resolve(root, 'dist/app/browser/runtime-config.json');

function parseDotenvValue(contents, key) {
  const line = contents
    .split(/\r?\n/)
    .filter(candidate => candidate.trimStart().startsWith(`${key}=`))
    .at(-1);
  if (!line) return '';

  const value = line.slice(line.indexOf('=') + 1).trim();
  if (
    value.length >= 2 &&
    ((value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'")))
  ) {
    return value.slice(1, -1);
  }
  return value;
}

let mapsKey = process.env.GOOGLE_MAPS_PLATFORM_KEY?.trim() ?? '';
if (!mapsKey) {
  try {
    mapsKey = parseDotenvValue(await readFile(resolve(root, '.env'), 'utf8'), 'GOOGLE_MAPS_PLATFORM_KEY');
  } catch (error) {
    if (error?.code !== 'ENOENT') throw error;
  }
}

await writeFile(
  outputPath,
  `${JSON.stringify({ GOOGLE_MAPS_PLATFORM_KEY: mapsKey })}\n`,
  { mode: 0o600 },
);

if (mapsKey) {
  console.log('Mobile runtime configuration written with a Google Maps browser key.');
} else {
  console.warn('Mobile runtime configuration has no Google Maps key; the standalone map will be used.');
}
