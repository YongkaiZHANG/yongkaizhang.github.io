import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = (process.argv[2] || 'http://localhost:8000').replace(/\/$/, '');
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 },
  deviceScaleFactor: 2, reducedMotion: 'reduce', acceptDownloads: true });
const page = await context.newPage();
const artifactDirectory = process.env.BROWSER_ARTIFACT_DIR;
if (artifactDirectory) {
  await mkdir(artifactDirectory, { recursive: true });
  await context.tracing.start({ screenshots: true, snapshots: true });
}
let failurePage = page;
const faults = [];
page.on('pageerror', error => faults.push(error.message));
page.on('response', response => {
  if (new URL(response.url()).origin === base && response.status() >= 400) {
    faults.push(response.status() + ' ' + response.url());
  }
});
page.on('requestfailed', request => {
  if (new URL(request.url()).origin === base && request.failure()?.errorText !== 'net::ERR_ABORTED') {
    faults.push(request.failure()?.errorText + ' ' + request.url());
  }
});

const change = (id, value) => page.locator(id).evaluate((element, next) => {
  element.value = next;
  element.dispatchEvent(new Event('input', { bubbles: true }));
}, value);
const result = id => page.locator(id + ' [role="status"]').innerText();

async function downloadJSON(button) {
  const downloaded = page.waitForEvent('download');
  await button.click();
  const file = await downloaded;
  return JSON.parse(await readFile(await file.path(), 'utf8'));
}

try {
  const sitemap = await (await page.request.get(base + '/sitemap.xml')).text();
  const paths = [...sitemap.matchAll(/<loc>https:\/\/yongkaizhang\.github\.io([^<]*)<\/loc>/g)].map(match => match[1]);
  assert.ok(paths.length >= 15);
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      for (const path of paths) {
        const response = await page.goto(base + path);
        assert.equal(response.status(), 200, path);
        if (await page.locator('html').getAttribute('data-theme') !== theme) await page.locator('.theme-switch').click();
        assert.equal(await page.locator('h1').count(), 1, path);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), width + 'px overflow at ' + path);
        if (path === '/experiments.html' || path === '/research.html') {
          const sizes = await page.locator('.lab-controls .actions button, .benchmark-controls .actions button')
            .evaluateAll(buttons => buttons.map(button => button.getBoundingClientRect().height));
          assert.ok(sizes.length > 0 && sizes.every(height => height >= 44 && height <= 50),
            width + 'px lab controls unexpectedly stretched or shrank: ' + sizes.join(', '));
        }
        if (path === '/research.html') {
          const rows = await page.locator('.benchmark-field select').evaluateAll(fields =>
            Object.values(fields.reduce((counts, field) => {
              const row = Math.round(field.getBoundingClientRect().top);
              counts[row] = (counts[row] ?? 0) + 1;
              return counts;
            }, {})));
          assert.deepEqual(rows, width === 320 ? [1, 1, 1, 1] : width <= 768 ? [2, 2] : [4]);
        }
      }
    }
  }

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base + '/');
  if (await page.locator('html').getAttribute('data-theme') === 'dark') await page.locator('.theme-switch').click();
  await page.reload();
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), 'Skip to content');
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'main');
  assert.equal(await page.locator('#tools .tool-link').count(), 3);
  await page.getByRole('button', { name: 'Collapse sidebar' }).click();
  assert.equal(await page.getByRole('button', { name: 'Expand sidebar' }).getAttribute('aria-expanded'), 'false');
  await page.getByRole('button', { name: 'Expand sidebar' }).click();
  assert.equal(await page.getByRole('button', { name: 'Collapse sidebar' }).getAttribute('aria-expanded'), 'true');
  await page.locator('.sidebar a[href="#projects"]').click();
  await page.locator('.sidebar a[href="#projects"][aria-current]').waitFor();
  await page.getByRole('button', { name: 'Switch to dark mode' }).click();
  await page.goto(base + '/experiments.html');
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');

  const experiments = ['corner-stitching', 'incremental-drc', 'lvs-matching', 'a-star-routing', 'common-centroid', 'ir-drop'];
  for (const experiment of experiments) {
    const section = page.locator('#' + experiment);
    const canvas = section.locator('canvas');
    assert.ok(await canvas.evaluate(element => element.width >= 1.9 * element.getBoundingClientRect().width));
    assert.ok(await canvas.evaluate(element => element.getContext('2d').getImageData(5, 5, 1, 1).data[3] === 255));
    const data = await downloadJSON(section.getByRole('button', { name: 'Export JSON' }));
    assert.equal(data.experiment, experiment);
    assert.equal(data.schemaVersion, 1);
    assert.ok(data.modelVersion > 0 && Object.keys(data.results).length > 0);
  }
  await change('#incremental-drc-offset', '3');
  assert.match(await result('#incremental-drc'), /4 distance checks.*Pair sets agree/);
  await page.selectOption('#lvs-matching-variant', 'short');
  assert.match(await result('#lvs-matching'), /^Mismatch/);
  await page.locator('#lvs-matching').getByRole('button', { name: 'Reset' }).click();
  await page.waitForFunction(() => document.querySelector('#lvs-matching [role="status"]').textContent.startsWith('Match.'));
  await change('#a-star-routing-clearance', '2');
  assert.match(await result('#a-star-routing'), /No route/);
  await page.selectOption('#centroid-weight', '2');
  assert.match(await result('#common-centroid'), /differ/);
  await change('#ir-drop-load', '0');
  assert.match(await result('#ir-drop'), /0\.00 mV/);

  await page.goto(base + '/research.html#hybrid-lab');
  await page.locator('#offset-x').focus();
  await page.keyboard.press('End');
  assert.equal(await page.locator('#lab-results').innerText(), '0 matched · 30 mismatched');
  const alignment = await downloadJSON(page.locator('#hybrid-lab').getByRole('button', { name: 'Export JSON' }));
  assert.equal(alignment.schemaVersion, 1);
  assert.equal(alignment.modelVersion, 1);
  assert.equal(alignment.results.mismatched, 30);
  await page.getByRole('button', { name: 'Reset controls' }).click();
  await page.waitForFunction(() => document.querySelector('#lab-results').textContent.startsWith('30 matched'));

  await page.selectOption('#benchmark-distribution', 'coincident');
  assert.equal(await page.locator('#benchmark-size').inputValue(), '20');
  await page.getByRole('button', { name: 'Run comparison' }).click();
  await page.locator('#benchmark-results').waitFor();
  const benchmark = await downloadJSON(page.locator('#hb-benchmark').getByRole('button', { name: 'Export JSON' }));
  assert.equal(benchmark.schemaVersion, 1);
  assert.equal(benchmark.modelVersion, 3);
  assert.equal(benchmark.version, benchmark.modelVersion);
  assert.equal(benchmark.agrees, true);
  assert.equal(benchmark.matchCount, 160000);
  assert.equal(benchmark.methods.spatialBuckets.checks, 160000);
  assert.equal(benchmark.methods.spatialBuckets.samples.length, 5);
  await page.locator('#hb-benchmark').getByRole('button', { name: 'Reset', exact: true }).click();
  await page.locator('#benchmark-results').waitFor({ state: 'hidden' });
  assert.equal(await page.locator('#benchmark-distribution').inputValue(), 'uniform');
  await page.selectOption('#benchmark-pitch', '4');
  await page.selectOption('#benchmark-size', '60');
  await page.selectOption('#benchmark-tolerance', '12');
  await page.getByRole('button', { name: 'Run comparison' }).click();
  await page.locator('#benchmark-results').waitFor();
  assert.match(await page.locator('#benchmark-status').innerText(), /Both methods found the same/);

  const noteIds = [
    'hybrid-bond-connectivity', 'spatial-bucketing', 'buffer-insertion', 'corner-stitching',
    'hierarchical-extraction', 'calibre-automation', 'antenna-effects', 'analog-layout',
    'browser-floorplanning', 'ai-layout'
  ];
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto(base + '/notes.html');
  assert.equal(await page.locator('details.note-entry[open]').count(), 0);
  assert.equal(await page.locator('details.note-entry').count(), noteIds.length);
  const initialNote = page.locator('#' + noteIds[0]);
  await initialNote.locator('summary').focus();
  await page.keyboard.press('Enter');
  assert.equal(await initialNote.getAttribute('open'), '');
  const headingIsVisible = selector => {
    const target = document.querySelector(selector)?.getBoundingClientRect();
    const sidebar = document.querySelector('.sidebar').getBoundingClientRect();
    return target && target.top >= 0 && target.bottom <= innerHeight &&
      (sidebar.right <= target.left || target.top >= sidebar.bottom);
  };
  for (const width of [320, 390, 768]) {
    await page.setViewportSize({ width, height: 900 });
    for (const theme of ['light', 'dark']) {
      if (await page.locator('html').getAttribute('data-theme') !== theme) await page.locator('.theme-switch').click();
      for (const id of noteIds) {
        await page.goto(base + '/notes.html#' + id);
        await page.locator('#' + id + '[open] .note-body').waitFor();
        await page.waitForFunction(headingIsVisible, '#' + id + ' summary');
      }
      await page.reload();
      await page.locator('#' + noteIds.at(-1) + '[open] .note-body').waitFor();
      await page.goto(base + '/research/adaptive-power-grid/research-001.html#reduction');
      await page.waitForFunction(headingIsVisible, '#reduction h2');
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });

  const researchSeries = '/research/adaptive-power-grid/';
  const researchArticle = researchSeries + 'research-001.html';
  await page.goto(base + '/research.html');
  await page.getByRole('link', { name: 'Explore Adaptive Power Grid Synthesis' }).click();
  assert.equal(new URL(page.url()).pathname, researchSeries);
  await page.locator('main a[href="research-001.html"]').click();
  assert.equal(new URL(page.url()).pathname, researchArticle);
  assert.match(await page.locator('h1').innerText(), /Hierarchical Electrical Modeling/);
  const figures = await page.locator('.research-figure img').evaluateAll(images =>
    images.map(image => image.complete && image.naturalWidth > 0 && image.alt.length > 0));
  assert.deepEqual(figures, Array(5).fill(true));
  const math = await page.locator('.math-scroll math').evaluateAll(nodes =>
    nodes.map(node => node.namespaceURI === 'http://www.w3.org/1998/Math/MathML' &&
      node.getBoundingClientRect().width > 0));
  assert.deepEqual(math, [true, true, true]);
  await page.getByRole('link', { name: 'Port reduction', exact: true }).click();
  assert.equal(new URL(page.url()).hash, '#reduction');
  await page.locator('#reduction .math-scroll').focus();
  assert.equal(await page.locator('#reduction .math-scroll').evaluate(el => el === document.activeElement), true);
  assert.equal(await page.locator('#results details').getAttribute('open'), null);
  for (const [label, filename] of [
    ['Python experiment', 'pdn_research_001.py'],
    ['Raw JSON results', 'pdn_research_001_results.json'],
    ['Plot source', 'make_figures.py']
  ]) {
    const event = page.waitForEvent('download');
    await page.getByRole('link', { name: label, exact: true }).click();
    const download = await event;
    assert.equal(download.suggestedFilename(), filename);
    const contents = await readFile(await download.path(), 'utf8');
    if (filename.endsWith('.py')) {
      assert.match(contents, /import (numpy|matplotlib)/);
      continue;
    }
    const data = JSON.parse(contents);
    assert.equal(data.network_checks, 3200);
    for (const [key, design] of Object.entries(data.designs)) {
      const row = page.locator(`[data-design="${key}"]`);
      const metrics = ['A', 'B'].map(model => {
        const { internal_drop_mV: drop, EM_utilization: em } = design.scenarios[model];
        return `${drop.toFixed(5)} / ${(Math.max(...em) * 100).toFixed(3)}%`;
      });
      assert.deepEqual(await row.locator('td').allTextContents(), [
        design.width_um.join(' / '), design.area_um2.toLocaleString('en-US'), ...metrics,
        Object.values(design.scenarios).every(model => model.pass) ? 'Yes' : 'No'
      ]);
    }
  }

  await page.goto(base + researchSeries);
  await page.getByRole('link', { name: /Research 002/ }).click();
  assert.equal(new URL(page.url()).pathname, researchSeries + 'research-002.html');
  assert.match(await page.locator('h1').innerText(), /Reusable IP Contracts/);
  const studyFigures = await page.locator('.research-figure img').evaluateAll(nodes =>
    nodes.map(image => image.complete && image.naturalWidth > 0 && image.alt.length > 0));
  assert.deepEqual(studyFigures, Array(6).fill(true));
  for (const [label,filename] of [['Numerical results','results.json'],
      ['Fixture specification','fixtures.json'], ['Source and figures','research002-source.zip']]) {
    const event = page.waitForEvent('download');
    await page.getByRole('link', { name: label, exact: true }).click();
    const download = await event;
    assert.equal(download.suggestedFilename(),filename);
    const contents = await readFile(await download.path());
    if (filename.endsWith('.zip')) assert.equal(contents.subarray(0,2).toString(),'PK');
    else assert.equal(JSON.parse(contents).schema_version,1);
  }

  await page.goto(base + researchSeries);
  await page.getByRole('link', { name: /Research 003/ }).click();
  assert.equal(new URL(page.url()).pathname, researchSeries + 'research-003.html');
  assert.match(await page.locator('h1').innerText(), /Incremental DC Solves/);
  const incrementalFigures = await page.locator('.research-figure img').evaluateAll(nodes =>
    nodes.map(image => image.complete && image.naturalWidth > 0 && image.alt.length > 0));
  assert.deepEqual(incrementalFigures, [true, true]);
  const benchmarkDownload = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Benchmark results', exact: true }).click();
  const benchmarkFile = await benchmarkDownload;
  assert.equal(benchmarkFile.suggestedFilename(), 'results.json');
  const incrementalResult = JSON.parse(await readFile(await benchmarkFile.path(), 'utf8'));
  assert.equal(incrementalResult.schema_version, 1);
  assert.equal(incrementalResult.tiles['8.88'].pitch_dbu, 8880);
  assert.equal(incrementalResult.cases.length, 4);

  await page.goto(base + researchSeries);
  await page.getByRole('link', { name: /Research 004A/ }).click();
  assert.equal(new URL(page.url()).pathname, researchSeries + 'research-004.html');
  await page.getByRole('heading', { name: 'Process-Aware Power-Grid Catalogs' }).waitFor();
  assert.equal(await page.locator('.research-figure img').evaluate(image => image.complete && image.naturalWidth > 0), true);
  for (const [label, expected] of [['Benchmark results', 'results.json'],
      ['GDS layouts and net manifest', 'research004-layouts.zip'],
      ['Source and reproduction package', 'research004-source.zip']]) {
    const event = page.waitForEvent('download');
    await page.getByRole('link', { name: label, exact: true }).click();
    const download = await event;
    assert.equal(download.suggestedFilename(), expected);
    const contents = await readFile(await download.path());
    if (expected.endsWith('.zip')) assert.equal(contents.subarray(0, 2).toString(), 'PK');
    else assert.equal(JSON.parse(contents).cases['parallel-recovery'].topology.counts.robust_feasible, 9);
  }
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      `Research 004 overflows at ${width}px`);
  }
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.goto(base + researchSeries);
  await page.getByRole('link', { name: /Research 004B/ }).click();
  assert.equal(new URL(page.url()).pathname, researchSeries + 'research-004b.html');
  assert.equal(await page.locator('.research-figure img').evaluate(image => image.complete && image.naturalWidth > 0), true);
  const extractedDownload = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Extracted benchmark results' }).click();
  const extracted = JSON.parse(await readFile(await (await extractedDownload).path(), 'utf8'));
  assert.equal(extracted.catalogue_designs, 81);
  assert.equal(extracted.pilot['parallel-recovery'].highs_option_milp.area_um2, 2.8761);

  const viewer = page.locator('[data-result-viewer]');
  const draw = viewer.locator('[data-plans] svg');
  await draw.first().waitFor();
  assert.equal(await draw.count(), 2);
  assert.match(await viewer.locator('[data-metrics] table').innerText(), /2\.8761/);
  const fixture = viewer.getByLabel('Benchmark fixture');
  await viewer.getByLabel('Load scenario').selectOption('Low');
  assert.match(await viewer.locator('[role="status"]').innerText(), /0\.55 mA/);
  await viewer.getByLabel('View', {exact:true}).selectOption('current');
  assert.ok(await draw.first().locator('path').count() > 0);
  await viewer.getByLabel('M2', {exact:true}).uncheck();
  assert.equal(await draw.first().locator('title').filter({hasText:/^M2 /}).count(), 0);
  await viewer.getByLabel('M2', {exact:true}).check();
  const originalBox = await draw.first().getAttribute('viewBox');
  await viewer.getByLabel('Zoom', {exact:true}).fill('2');
  assert.notEqual(await draw.first().getAttribute('viewBox'), originalBox);
  await viewer.getByLabel('Zoom', {exact:true}).fill('1');
  await viewer.getByLabel('First algorithm').selectOption('dcfo_direct');
  assert.match(await viewer.locator('.result-plan').first().innerText(), /DCFO direct/);
  await viewer.getByLabel('Load scenario').selectOption('Peak');
  await viewer.getByLabel('View', {exact:true}).selectOption('utilization');
  assert.ok(await draw.first().locator('title').filter({hasText:/^V1 ·/}).count() > 0);
  assert.ok(await viewer.locator('[data-guard] svg').count());
  await viewer.locator('.result-plan').first().getByText('Inspect node and branch values').click();
  assert.ok(await viewer.getByRole('table', {name:'Oriented branch values'}).first().isVisible());
  if (artifactDirectory) {
    await viewer.locator('.result-plan').first().getByText('Inspect node and branch values').click();
    await viewer.getByLabel('First algorithm').selectOption('uniform');
    await viewer.locator('[data-plans]').screenshot({path:join(artifactDirectory,'research-results-desktop.png')});
  }
  await fixture.selectOption('capacity-infeasible');
  assert.equal(await draw.count(), 0);
  assert.match(await viewer.locator('[data-case-note]').innerText(), /7\.6 mA/);
  await fixture.selectOption('mandatory-transfer');
  assert.equal(await draw.count(), 2);
  assert.match(await viewer.locator('.result-plan').first().innerText(), /Infeasible/);
  await page.goto(base + researchSeries + 'research-004.html');
  await viewer.locator('[data-guard] svg').waitFor();
  await viewer.getByLabel('View', {exact:true}).selectOption('voltage');
  assert.ok(await draw.first().locator('circle').count());
  await viewer.getByLabel('Second algorithm').selectOption('width_only');
  assert.equal(await draw.count(), 1);
  assert.match(await viewer.locator('.result-plan').nth(1).innerText(), /No feasible layout/);
  await viewer.getByLabel('Second algorithm').selectOption('guard-0.01');
  assert.equal(await draw.count(), 2);
  for (const width of [320,390,768,1440]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),
      `Results viewer overflows at ${width}px`);
  }
  if (artifactDirectory) {
    await page.setViewportSize({width:390,height:900});
    await viewer.locator('.result-plot').evaluate(node => node.scrollIntoView({block:'center',behavior:'instant'}));
    await page.screenshot({path:join(artifactDirectory,'research-results-mobile.png')});
  }
  await page.setViewportSize({width:1440,height:1000});

  await page.goto(base + '/');
  assert.equal(await page.locator('#workflow').count(), 0);
  await page.getByRole('link', {name:'Inspect the top-metal paths'}).click();
  await page.waitForURL(base + researchSeries + '#top-metal');
  await page.waitForFunction(headingIsVisible, '#top-metal h2');
  const topMetal = page.locator('#top-metal');
  assert.match(await topMetal.innerText(), /8,438 via4 cuts/);
  assert.deepEqual(await topMetal.locator('img').evaluateAll(images =>
    images.map(image => image.complete && image.naturalWidth > 0)), [true, true]);
  await page.getByRole('link', {name:'Trace the limiting IP'}).click();
  assert.equal(page.url(), base + researchSeries + 'research-004c.html#findings');
  await viewer.locator('[data-tradeoff] svg').waitFor();
  await page.waitForFunction(headingIsVisible, '#findings h2');
  assert.equal(await draw.count(), 2);
  assert.match(await viewer.locator('[data-metrics] table').innerText(), /5\.0363/);
  assert.ok(await draw.first().locator('title').filter({hasText:'filter · core'}).count());
  await viewer.getByLabel('View', {exact:true}).selectOption('voltage');
  const ioSource = draw.first().locator('circle').filter({
    hasText:/io\.VDD\.source0 · 0\.800000 V · 0\.800 V nominal · 0\.000 mV deviation/
  });
  const coreSource = draw.first().locator('circle').filter({
    hasText:/core\.VDD\.source0 · 1\.000000 V · 1\.000 V nominal · 0\.000 mV deviation/
  });
  assert.equal(await ioSource.count(), 1);
  assert.equal(await ioSource.getAttribute('fill'), await coreSource.getAttribute('fill'));
  const scaleNote = await viewer.locator('[data-display-note]').innerText();
  assert.ok(Number(scaleNote.match(/represent ([\d.]+) mV/)[1]) < 200);
  await viewer.getByLabel('View', {exact:true}).selectOption('current');
  assert.ok(await draw.first().locator('path').count());
  await fixture.selectOption('offset-macros');
  assert.match(await viewer.locator('[data-case-note]').innerText(), /Held Out/);
  assert.match(await viewer.locator('.result-plan').first().innerText(), /Search exhausted/);
  for (const width of [320,390,768,1440]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),
      `004C viewer overflows at ${width}px`);
  }
  await fixture.selectOption('via-limited');
  assert.equal(await draw.count(), 0);
  assert.match(await viewer.locator('[data-case-note]').innerText(), /1\.14 mA/);
  if (artifactDirectory) {
    await fixture.selectOption('shared-trunks');
    await viewer.locator('[data-plans]').screenshot({path:join(artifactDirectory,'research-results-multi-ip.png')});
  }
  await page.setViewportSize({width:1440,height:1000});

  if (process.env.AXE_SCRIPT) {
    const accessibilityPages = [
      { width: 1440, paths: ['/', '/about.html', '/research.html', '/experiments.html', '/notes.html',
        '/projects/pixel-array.html', '/articles/hybrid-bond-scale.html', researchSeries, researchArticle, researchSeries + 'research-002.html', researchSeries + 'research-003.html', researchSeries + 'research-004.html', researchSeries + 'research-004b.html', researchSeries + 'research-004c.html'] },
      { width: 390, paths: ['/projects/hybrid-bond.html', '/projects/smart-buffer.html',
        '/projects/pin-placement.html', '/projects/release-automation.html', '/articles/corner-stitching-drc.html',
        '/articles/analog-layout-automation.html', '/articles/hybrid-bond-scale.html', researchArticle,
        researchSeries + 'research-002.html', researchSeries + 'research-003.html', researchSeries + 'research-004.html', researchSeries + 'research-004b.html', researchSeries + 'research-004c.html'] }
    ];
    for (const { width, paths } of accessibilityPages) {
      await page.setViewportSize({ width, height: 900 });
      for (const theme of ['light', 'dark']) {
        for (const path of paths) {
          await page.goto(base + path);
          if (await page.locator('html').getAttribute('data-theme') !== theme) await page.locator('.theme-switch').click();
          await page.addScriptTag({ path: process.env.AXE_SCRIPT });
          const violations = await page.evaluate(async () => (await axe.run({
            runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] }
          })).violations.map(({ id, nodes }) => [id, nodes.map(node => node.target)]));
          assert.deepEqual(violations, [], width + ' ' + theme + ' ' + path + ' ' + JSON.stringify(violations));
        }
      }
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
  }
  await page.goto(base + '/about.html#cv');
  const cvDownload = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download public CV' }).click();
  assert.equal((await readFile(await (await cvDownload).path())).subarray(0, 5).toString(), '%PDF-');

  const recovery = await context.newPage();
  failurePage = recovery;
  await recovery.addInitScript(() => {
    window.testWorkers = [];
    window.Worker = class {
      constructor() { window.testWorkers.push(this); }
      postMessage() {}
      terminate() { this.terminated = true; }
    };
  });
  await recovery.goto(base + '/research.html#hb-benchmark');
  const run = recovery.getByRole('button', { name: 'Run comparison' });
  const cancel = recovery.getByRole('button', { name: 'Cancel', exact: true });
  await run.click();
  assert.equal(await run.isDisabled(), true);
  await recovery.evaluate(() => { window.staleMessage = window.testWorkers[0].onmessage; });
  await cancel.click();
  assert.match(await recovery.locator('#benchmark-status').innerText(), /cancelled/);
  assert.equal(await run.isEnabled(), true);
  assert.equal(await recovery.locator('#benchmark-size').isEnabled(), true);
  assert.equal(await recovery.locator('#hb-benchmark [data-export]').isDisabled(), true);
  await run.click();
  await recovery.evaluate(() => window.staleMessage({ data: { error: 'stale result' } }));
  assert.match(await recovery.locator('#benchmark-status').innerText(), /Measuring/);
  await recovery.evaluate(() => window.testWorkers[1].onmessageerror());
  assert.match(await recovery.locator('#benchmark-status').innerText(), /could not be read/);
  assert.equal(await run.isEnabled(), true);
  await run.click();
  await recovery.evaluate(() => window.testWorkers[2].onerror({ preventDefault() {} }));
  assert.match(await recovery.locator('#benchmark-status').innerText(), /failed to start or run/);
  assert.equal(await recovery.evaluate(() => window.testWorkers.every(worker => worker.terminated)), true);
  assert.equal(await cancel.isDisabled(), true);
  await recovery.close();
  failurePage = page;

  for (const path of ['/cv.pdf', '/examples/pixel-array.xlsx', '/examples/floorplan.svg', '/examples/array-summary.il']) {
    assert.equal((await page.request.get(base + path)).status(), 200, path);
  }
  assert.deepEqual(faults, []);
  console.log('Verified ' + paths.length + ' pages at 320, 390, 768, and 1440 px in both themes, keyboard and theme controls, all eight labs, exports, downloads, note fragments, research figures and data, native math, worker recovery, and browser error checks.');
  if (process.env.AXE_SCRIPT) console.log('Automated accessibility checks passed on fourteen desktop and thirteen mobile pages in both themes.');
} catch (error) {
  if (artifactDirectory) {
    await Promise.allSettled([
      failurePage.screenshot({ path: join(artifactDirectory, 'failure.png'), fullPage: true, timeout: 5000 }),
      writeFile(join(artifactDirectory, 'failure.txt'), error.stack + '\n' + faults.join('\n')),
      context.tracing.stop({ path: join(artifactDirectory, 'trace.zip') })
    ]);
  }
  throw error;
} finally {
  await browser.close();
}
