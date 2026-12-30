#!/usr/bin/env node
// Regenerate the public CV PDF from scripts/cv-template.html.tpl.
// Run: PLAYWRIGHT_MODULE=playwright node scripts/build_cv.mjs
// (or simply `node scripts/build_cv.mjs` after `npm ci`).
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = join(dirname(fileURLToPath(import.meta.url)), '..');

const template = await readFile(join(root, 'scripts/cv-template.html.tpl'), 'utf8');
const fontCss = await readFile(join(root, 'assets/type/font.css'), 'utf8');
const html = template.replace('/*__FONT_CSS__*/', fontCss);

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
try {
  const page = await browser.newPage();
  await page.setContent(html, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  const layout = await page.evaluate(() => {
    const sheet = document.querySelector('.page').getBoundingClientRect();
    return { pageWidth: Math.round(sheet.width), pageHeight: Math.round(sheet.height) };
  });
  await page.emulateMedia({ media: 'print' });
  const pdf = await page.pdf({ format: 'A4', printBackground: true, preferCSSPageSize: true });
  await writeFile(join(root, 'cv.pdf'), pdf);
  const hash = createHash('sha256').update(pdf).digest('hex').slice(0, 16);
  const aboutPath = join(root, 'about.html');
  const about = await readFile(aboutPath, 'utf8');
  const updated = about.replace(/cv\.pdf\?v=[0-9a-f]{16}/, `cv.pdf?v=${hash}`);
  if (updated !== about) await writeFile(aboutPath, updated);
  console.log(`Wrote cv.pdf (${pdf.length} bytes, hash ${hash}). Page layout: ${layout.pageWidth}×${layout.pageHeight}px (A4 is 794×1123 at 96 dpi).`);
} finally {
  await browser.close();
}
