// Pixel size of a local image from its first bytes, so the page can reserve
// the space before the image loads. Null whenever the format or file is not
// understood; the page then just lays out without it.
import { closeSync, openSync, readSync } from 'node:fs';

const HEAD_BYTES = 256 * 1024;

function head(file) {
  const fd = openSync(file, 'r');
  try {
    const buf = Buffer.alloc(HEAD_BYTES);
    return buf.subarray(0, readSync(fd, buf, 0, HEAD_BYTES, 0));
  } finally {
    closeSync(fd);
  }
}

function png(b) {
  if (b.length < 24 || b.readUInt32BE(0) !== 0x89504e47 || b.toString('latin1', 12, 16) !== 'IHDR') return null;
  return { width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
}

function gif(b) {
  if (b.length < 10 || b.toString('latin1', 0, 4) !== 'GIF8') return null;
  return { width: b.readUInt16LE(6), height: b.readUInt16LE(8) };
}

function webp(b) {
  if (b.length < 30 || b.toString('latin1', 0, 4) !== 'RIFF' || b.toString('latin1', 8, 12) !== 'WEBP') return null;
  const chunk = b.toString('latin1', 12, 16);
  if (chunk === 'VP8 ') return { width: b.readUInt16LE(26) & 0x3fff, height: b.readUInt16LE(28) & 0x3fff };
  if (chunk === 'VP8L') {
    const bits = b.readUInt32LE(21);
    return { width: (bits & 0x3fff) + 1, height: ((bits >>> 14) & 0x3fff) + 1 };
  }
  if (chunk === 'VP8X') return { width: b.readUIntLE(24, 3) + 1, height: b.readUIntLE(27, 3) + 1 };
  return null;
}

// EXIF orientations 5 to 8 are rotated a quarter turn, so width and height
// swap on screen.
function exifRotated(b, start, end) {
  if (b.toString('latin1', start, start + 6) !== 'Exif\0\0') return false;
  const tiff = start + 6;
  const little = b.toString('latin1', tiff, tiff + 2) === 'II';
  const u16 = (at) => (little ? b.readUInt16LE(at) : b.readUInt16BE(at));
  const u32 = (at) => (little ? b.readUInt32LE(at) : b.readUInt32BE(at));
  const ifd = tiff + u32(tiff + 4);
  if (ifd + 2 > end) return false;
  for (let i = 0, n = u16(ifd); i < n; i += 1) {
    const entry = ifd + 2 + i * 12;
    if (entry + 12 > end) return false;
    if (u16(entry) === 0x0112) return u16(entry + 8) >= 5 && u16(entry + 8) <= 8;
  }
  return false;
}

function jpeg(b) {
  if (b.length < 4 || b[0] !== 0xff || b[1] !== 0xd8) return null;
  let rotated = false;
  let at = 2;
  while (at + 9 < b.length) {
    if (b[at] !== 0xff) return null;
    const marker = b[at + 1];
    const length = b.readUInt16BE(at + 2);
    if (marker === 0xe1 && !rotated) rotated = exifRotated(b, at + 4, Math.min(at + 2 + length, b.length));
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
      const height = b.readUInt16BE(at + 5);
      const width = b.readUInt16BE(at + 7);
      return rotated ? { width: height, height: width } : { width, height };
    }
    at += 2 + length;
  }
  return null;
}

// AVIF keeps its size in the `ispe` property box.
function avif(b) {
  if (b.length < 12 || b.toString('latin1', 4, 8) !== 'ftyp') return null;
  const at = b.indexOf('ispe', 0, 'latin1');
  if (at < 0 || at + 16 > b.length) return null;
  return { width: b.readUInt32BE(at + 8), height: b.readUInt32BE(at + 12) };
}

// Plain pixel or unitless width and height on the root element, else the
// viewBox.
function svg(b) {
  const tag = /<svg\b[^>]*>/i.exec(b.toString('utf8', 0, Math.min(b.length, 8192)))?.[0];
  if (!tag) return null;
  const attr = (name) => new RegExp(`\\s${name}\\s*=\\s*["']\\s*([\\d.]+)(?:px)?\\s*["']`, 'i').exec(tag)?.[1];
  const width = Number(attr('width'));
  const height = Number(attr('height'));
  if (width > 0 && height > 0) return { width: Math.round(width), height: Math.round(height) };
  const box = /\sviewBox\s*=\s*["']([^"']+)["']/i.exec(tag)?.[1].trim().split(/[\s,]+/).map(Number);
  if (box?.length === 4 && box[2] > 0 && box[3] > 0) return { width: Math.round(box[2]), height: Math.round(box[3]) };
  return null;
}

export function imageSize(file) {
  let b;
  try {
    b = head(file);
  } catch {
    return null;
  }
  for (const read of [png, gif, webp, jpeg, avif, svg]) {
    try {
      const size = read(b);
      if (size) return size.width > 0 && size.height > 0 ? size : null;
    } catch {
      // a truncated or odd header: try the next format
    }
  }
  return null;
}
