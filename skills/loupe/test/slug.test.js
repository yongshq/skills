import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { configuredPort, DEFAULT_PORT, slugFor } from '../src/paths.js';

test('slug is readable and stable for the same file', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-slug-'));
  const file = join(dir, 'Shed Plan.md');
  writeFileSync(file, '# x');
  const slug = slugFor(file);
  assert.match(slug, /^shed-plan-[0-9a-f]{8}$/);
  assert.equal(slugFor(file), slug);
  assert.equal(slugFor(join(dir, '.', 'Shed Plan.md')), slug);
});

test('a symlink to the same file gets the same slug', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-slug-'));
  const file = join(dir, 'notes.md');
  writeFileSync(file, '# x');
  symlinkSync(file, join(dir, 'link.md'));
  assert.equal(slugFor(join(dir, 'link.md')), slugFor(file));
});

test('same name in different folders gets different slugs', () => {
  const dir = mkdtempSync(join(tmpdir(), 'loupe-slug-'));
  mkdirSync(join(dir, 'a'));
  mkdirSync(join(dir, 'b'));
  const a = slugFor(join(dir, 'a', 'notes.md'));
  const b = slugFor(join(dir, 'b', 'notes.md'));
  assert.notEqual(a, b);
  assert.ok(a.startsWith('notes-') && b.startsWith('notes-'));
});

test('port comes from LOUPE_PORT when valid', () => {
  assert.equal(configuredPort({}), DEFAULT_PORT);
  assert.equal(configuredPort({ LOUPE_PORT: '51000' }), 51000);
  assert.equal(configuredPort({ LOUPE_PORT: 'nope' }), DEFAULT_PORT);
});
