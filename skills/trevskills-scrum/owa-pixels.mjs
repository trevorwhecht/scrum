#!/usr/bin/env node
// Decodes a blank photo and its mockup for owa_center.py, with the sharp package of the onewitharts checkout.
//
// node owa-pixels.mjs <owa dir> <blank URL> <mockup URL>
//
// Stdout is "<width> <height>\n", then the blank's RGB bytes and the mockup's, both at that one size (at most 800 px on the
// long side, flattened on white, no padding). Exit 3: sharp cannot be loaded. Exit 1: a photo cannot be fetched or decoded,
// or the two are not the same shape. Each says why on stderr. Only plain GETs are sent.
import { createRequire } from "node:module";
import path from "node:path";

const LONG_SIDE = 800;
const SHAPE_TOLERANCE = 0.01;

const [owaDir, blankUrl, mockupUrl] = process.argv.slice(2);

function fail(code, message) {
  process.stderr.write(message);
  process.exit(code);
}

let sharp;
try {
  sharp = createRequire(path.resolve(owaDir, "package.json"))("sharp");
} catch {
  fail(3, `sharp is not installed in ${owaDir}`);
}

async function download(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`status ${response.status} for a photo`);
  return Buffer.from(await response.arrayBuffer());
}

const decode = (bytes, resize) =>
  sharp(bytes)
    .flatten({ background: "#ffffff" })
    .resize(resize)
    .toColourspace("srgb")
    .raw()
    .toBuffer({ resolveWithObject: true });

try {
  const [blank, mockup] = await Promise.all([download(blankUrl), download(mockupUrl)]);
  const first = await decode(blank, { width: LONG_SIDE, height: LONG_SIDE, fit: "inside", withoutEnlargement: true });
  const { width, height } = first.info;
  const shape = await sharp(mockup).metadata();
  if (Math.abs(shape.width / shape.height / (width / height) - 1) > SHAPE_TOLERANCE) {
    throw new Error("the mockup and the blank photo are different shapes");
  }
  const second = await decode(mockup, { width, height, fit: "fill" });
  process.stdout.write(`${width} ${height}\n`);
  process.stdout.write(first.data);
  process.stdout.write(second.data);
} catch (error) {
  fail(1, error.message);
}
