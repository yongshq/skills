import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { describeBrowser } from '../src/cli.js';
import { configFile, resolveBrowser } from '../src/open.js';

const userHome = '/Users/someone';

// A loupe home, optionally holding a config.json with the given text.
function home(config) {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-open-'));
  if (config !== undefined) writeFileSync(configFile(dir), config);
  return dir;
}

// Only the listed app bundles exist.
function installed(...apps) {
  const present = new Set(apps);
  return (path) => present.has(path);
}

function resolveWith({ env = {}, platform = 'darwin', exists = installed(), warnings = [] } = {}) {
  return resolveBrowser({ env, platform, userHome, exists, warn: (line) => warnings.push(line) });
}

test('macOS default prefers Edge Dev over Edge', () => {
  const env = { LOUPE_HOME: home() };
  const exists = installed('/Applications/Microsoft Edge Dev.app', '/Applications/Microsoft Edge.app');
  assert.deepEqual(resolveWith({ env, exists }), {
    browser: 'Microsoft Edge Dev',
    source: 'default',
    reason: '/Applications/Microsoft Edge Dev.app is installed',
  });
});

test('Edge Dev in ~/Applications counts as installed', () => {
  const env = { LOUPE_HOME: home() };
  const exists = installed(`${userHome}/Applications/Microsoft Edge Dev.app`, '/Applications/Microsoft Edge.app');
  const choice = resolveWith({ env, exists });
  assert.equal(choice.browser, 'Microsoft Edge Dev');
  assert.equal(choice.reason, `${userHome}/Applications/Microsoft Edge Dev.app is installed`);
});

test('without Edge Dev the default is Edge', () => {
  const env = { LOUPE_HOME: home() };
  const choice = resolveWith({ env, exists: installed('/Applications/Microsoft Edge.app') });
  assert.equal(choice.browser, 'Microsoft Edge');
  assert.equal(choice.source, 'default');
});

test('without either Edge the system default is used', () => {
  const choice = resolveWith({ env: { LOUPE_HOME: home() } });
  assert.equal(choice.browser, null);
  assert.equal(choice.source, 'default');
  assert.match(describeBrowser(choice), /^browser: system default \(default: neither Microsoft Edge Dev nor Microsoft Edge is installed\)$/);
});

test('other systems default to the system opener, not Edge', () => {
  const exists = installed('/Applications/Microsoft Edge Dev.app');
  const choice = resolveWith({ env: { LOUPE_HOME: home() }, platform: 'linux', exists });
  assert.equal(choice.browser, null);
});

test('config.json browser beats the default', () => {
  const dir = home('{"browser": "Firefox"}');
  const exists = installed('/Applications/Microsoft Edge Dev.app');
  const choice = resolveWith({ env: { LOUPE_HOME: dir }, exists });
  assert.deepEqual(choice, { browser: 'Firefox', source: 'config', reason: configFile(dir) });
  assert.equal(describeBrowser(choice), `browser: Firefox (config: ${configFile(dir)})`);
});

test('LOUPE_BROWSER beats config.json and the default', () => {
  const env = { LOUPE_HOME: home('{"browser": "Firefox"}'), LOUPE_BROWSER: 'Safari' };
  const exists = installed('/Applications/Microsoft Edge Dev.app');
  const choice = resolveWith({ env, exists });
  assert.deepEqual(choice, { browser: 'Safari', source: 'env', reason: 'LOUPE_BROWSER' });
  assert.equal(describeBrowser(choice), 'browser: Safari (env: LOUPE_BROWSER)');
});

test('invalid config.json is warned about and ignored', () => {
  const dir = home('{"browser": ');
  const warnings = [];
  const choice = resolveWith({ env: { LOUPE_HOME: dir }, exists: installed('/Applications/Microsoft Edge.app'), warnings });
  assert.equal(choice.browser, 'Microsoft Edge');
  assert.equal(choice.source, 'default');
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /not valid JSON/);
  assert.ok(warnings[0].includes(configFile(dir)));
});

test('a config.json without a usable browser falls back quietly or with a warning', () => {
  const quiet = [];
  assert.equal(resolveWith({ env: { LOUPE_HOME: home('{}') }, warnings: quiet }).source, 'default');
  assert.deepEqual(quiet, []);
  const loud = [];
  assert.equal(resolveWith({ env: { LOUPE_HOME: home('{"browser": 3}') }, warnings: loud }).source, 'default');
  assert.equal(loud.length, 1);
});

test('a missing config.json is not warned about', () => {
  const warnings = [];
  resolveWith({ env: { LOUPE_HOME: join(home(), 'nowhere') }, warnings });
  assert.deepEqual(warnings, []);
});
