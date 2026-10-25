import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { imageSize } from '../src/imagesize.js';

const dir = mkdtempSync(join(tmpdir(), 'loupe-size-'));
const file = (name, data) => {
  const path = join(dir, name);
  writeFileSync(path, data);
  return path;
};

function png(w, h) {
  const b = Buffer.alloc(33);
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).copy(b, 0);
  b.writeUInt32BE(13, 8);
  b.write('IHDR', 12, 'latin1');
  b.writeUInt32BE(w, 16);
  b.writeUInt32BE(h, 20);
  return b;
}

function gif(w, h) {
  const b = Buffer.alloc(13);
  b.write('GIF89a', 0, 'latin1');
  b.writeUInt16LE(w, 6);
  b.writeUInt16LE(h, 8);
  return b;
}

// SOI, optional APP1 Exif with an orientation tag, then SOF0.
function jpeg(w, h, orientation) {
  const parts = [Buffer.from([0xff, 0xd8])];
  if (orientation) {
    const tiff = Buffer.alloc(8 + 2 + 12 + 4);
    tiff.write('MM', 0, 'latin1');
    tiff.writeUInt16BE(42, 2);
    tiff.writeUInt32BE(8, 4);
    tiff.writeUInt16BE(1, 8);
    tiff.writeUInt16BE(0x0112, 10);
    tiff.writeUInt16BE(3, 12);
    tiff.writeUInt32BE(1, 14);
    tiff.writeUInt16BE(orientation, 18);
    const body = Buffer.concat([Buffer.from('Exif\0\0', 'latin1'), tiff]);
    const head = Buffer.from([0xff, 0xe1, 0, 0]);
    head.writeUInt16BE(body.length + 2, 2);
    parts.push(head, body);
  }
  const sof = Buffer.from([0xff, 0xc0, 0, 17, 8, 0, 0, 0, 0, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1]);
  sof.writeUInt16BE(h, 5);
  sof.writeUInt16BE(w, 7);
  parts.push(sof);
  return Buffer.concat(parts);
}

function webpLossless(w, h) {
  const b = Buffer.alloc(30);
  b.write('RIFF', 0, 'latin1');
  b.write('WEBP', 8, 'latin1');
  b.write('VP8L', 12, 'latin1');
  b[20] = 0x2f;
  b.writeUInt32LE((w - 1) | ((h - 1) << 14), 21);
  return b;
}

test('reads png, gif, jpeg, webp, and svg sizes', () => {
  assert.deepEqual(imageSize(file('a.png', png(1200, 800))), { width: 1200, height: 800 });
  assert.deepEqual(imageSize(file('a.gif', gif(40, 30))), { width: 40, height: 30 });
  assert.deepEqual(imageSize(file('a.jpg', jpeg(640, 480))), { width: 640, height: 480 });
  assert.deepEqual(imageSize(file('a.webp', webpLossless(300, 150))), { width: 300, height: 150 });
  assert.deepEqual(imageSize(file('a.svg', '<svg xmlns="http://www.w3.org/2000/svg" width="120px" height="60">')), { width: 120, height: 60 });
  assert.deepEqual(imageSize(file('b.svg', '<svg viewBox="0 0 400 100" width="100%">')), { width: 400, height: 100 });
});

test('a rotated jpeg reports its on-screen size', () => {
  assert.deepEqual(imageSize(file('r.jpg', jpeg(640, 480, 6))), { width: 480, height: 640 });
  assert.deepEqual(imageSize(file('u.jpg', jpeg(640, 480, 3))), { width: 640, height: 480 });
});

test('unknown, truncated, or missing files give null', () => {
  assert.equal(imageSize(file('x.png', 'not an image')), null);
  assert.equal(imageSize(file('t.jpg', Buffer.from([0xff, 0xd8, 0xff]))), null);
  assert.equal(imageSize(join(dir, 'missing.png')), null);
});
