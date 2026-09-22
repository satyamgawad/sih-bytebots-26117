/** Create a tiny dependency-free PNG for the local vision transport check. */
import { deflateSync } from "node:zlib";
import { writeFileSync } from "node:fs";

const width = 480;
const height = 300;
const pixels = Buffer.alloc((width * 3 + 1) * height);

function setPixel(x, y, red, green, blue) {
  if (x < 0 || y < 0 || x >= width || y >= height) return;
  const offset = y * (width * 3 + 1) + 1 + x * 3;
  pixels[offset] = red;
  pixels[offset + 1] = green;
  pixels[offset + 2] = blue;
}

for (let y = 0; y < height; y += 1) {
  pixels[y * (width * 3 + 1)] = 0;
  for (let x = 0; x < width; x += 1) setPixel(x, y, 248, 250, 252);
}

for (let y = 100; y < 220; y += 1) {
  for (let x = 40; x < 245; x += 1) setPixel(x, y, 45, 118, 185);
}
for (let y = 145; y < 175; y += 1) {
  for (let x = 245; x < 320; x += 1) setPixel(x, y, 100, 116, 139);
}
for (let y = 85; y < 235; y += 1) {
  for (let x = 320; x < 470; x += 1) {
    const distance = (x - 395) ** 2 + (y - 160) ** 2;
    if (distance < 62 ** 2) setPixel(x, y, 198, 40, 40);
  }
}
for (let y = 25; y < 95; y += 1) {
  for (let x = 330; x < 470; x += 1) {
    const centredX = Math.abs(x - 400);
    if (y >= 25 + centredX) setPixel(x, y, 251, 191, 36);
  }
}
for (let y = 46; y < 74; y += 1) {
  for (let x = 394; x < 406; x += 1) setPixel(x, y, 69, 26, 3);
}
for (let y = 81; y < 91; y += 1) {
  for (let x = 394; x < 406; x += 1) setPixel(x, y, 69, 26, 3);
}

function crc32(buffer) {
  let value = 0xffffffff;
  for (const byte of buffer) {
    value ^= byte;
    for (let bit = 0; bit < 8; bit += 1) value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0);
  }
  return (value ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const typeBuffer = Buffer.from(type, "ascii");
  const result = Buffer.alloc(12 + data.length);
  result.writeUInt32BE(data.length, 0);
  typeBuffer.copy(result, 4);
  data.copy(result, 8);
  result.writeUInt32BE(crc32(Buffer.concat([typeBuffer, data])), 8 + data.length);
  return result;
}

const header = Buffer.from("89504e470d0a1a0a", "hex");
const ihdr = Buffer.alloc(13);
ihdr.writeUInt32BE(width, 0);
ihdr.writeUInt32BE(height, 4);
ihdr[8] = 8;
ihdr[9] = 2;
writeFileSync(
  "tests/fixtures/phase2_safety_diagram.png",
  Buffer.concat([header, chunk("IHDR", ihdr), chunk("IDAT", deflateSync(pixels)), chunk("IEND", Buffer.alloc(0))]),
);
