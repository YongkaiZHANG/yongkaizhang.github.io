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
        assert.ok(await page.locator('.page-footer a').evaluateAll(links =>
          links.every(link => link.getBoundingClientRect().height >= 44)), width + 'px footer link target');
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
  assert.equal(await page.getByRole('link', { name: 'Documentation: Pixel Array Generator' }).count(), 1);
  assert.equal(await page.getByRole('link', { name: 'Documentation: IC Floorplanner' }).count(), 1);
  assert.equal(await page.getByRole('link', { name: 'Documentation: SKILL Editor' }).count(), 1);
  assert.match(await page.locator('#home p').innerText(), /^I build EDA tools for layout automation and physical verification\./);
  assert.match(await page.locator('.benchmark-claim').innerText(), /All-pairs search[\s\S]*160,000[\s\S]*Spatial buckets[\s\S]*400/);
  await page.getByRole('button', { name: 'Collapse sidebar' }).click();
  assert.equal(await page.getByRole('button', { name: 'Expand sidebar' }).getAttribute('aria-expanded'), 'false');
  await page.getByRole('button', { name: 'Expand sidebar' }).click();
  assert.equal(await page.getByRole('button', { name: 'Collapse sidebar' }).getAttribute('aria-expanded'), 'true');
  await page.locator('.sidebar a[href="#projects"]').click();
  await page.locator('.sidebar a[href="#projects"][aria-current]').waitFor();
  // Measure the rendered squares, independently of the caption and CSS transform.
  const checkPads = async (area, dx, dy) => {
    const pads = await page.locator('.pair > rect, .pair > .moving rect, .pair [clip-path] rect')
      .evaluateAll(rects => rects.map(rect => {
        const { a, b, c, d, e, f } = rect.getScreenCTM();
        return [a, b, c, d, e, f];
      }));
    const [fixed, moving, hatch] = pads;
    const near = (x, y) => assert.ok(Math.abs(x - y) < 0.001, x + ' vs ' + y);
    moving.forEach((v, i) => near(v, hatch[i]));
    for (const [a, b, c, d] of pads) {
      near(b, 0);
      near(c, 0);
      near(a, d);
      near(a, fixed[0]);
    }
    const scale = 25 * fixed[0];
    const x = (moving[4] - fixed[4]) / scale;
    const y = (fixed[5] - moving[5]) / scale;
    near(x, dx);
    near(y, dy);
    near((6 - x) * (6 - y), area);
    assert.equal(await page.locator('.alignment strong:visible').innerText(), area + ' µm²');
  };
  await checkPads(12, 4, 0);
  await page.getByRole('radio', { name: 'Horizontal' }).focus();
  await page.keyboard.press('ArrowRight');
  await checkPads(10.08, 2.4, 3.2);
  assert.match(await page.locator('.pad-readout').innerText(), /From horizontal: 12 → 10\.08[\s\S]*−16%/);
  await page.keyboard.press('ArrowLeft');
  await checkPads(12, 4, 0);
  await page.setViewportSize({ width: 390, height: 840 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForFunction(() => getComputedStyle(document.querySelector('.identity-text')).clipPath === 'inset(50%)');
  assert.ok(await page.locator('.page-footer a').evaluate(el => el.getBoundingClientRect().height >= 44));
  const aboutRows = await page.locator('#about .actions a').evaluateAll(links => links.map(link => Math.round(link.getBoundingClientRect().top)));
  assert.ok(aboutRows[0] < aboutRows[1] && aboutRows[1] === aboutRows[2], 'narrow contact actions should form two deliberate rows');
  const menu = page.getByRole('button', { name: 'Open navigation' });
  await menu.waitFor();
  assert.equal(await page.locator('#sidebar-nav').isVisible(), false);
  await menu.click();
  await page.keyboard.press('Tab');
  assert.ok(await page.locator('#sidebar-nav a:first-child').evaluate(a => a === document.activeElement));
  await page.keyboard.press('Escape');
  assert.ok(await menu.evaluate(button => button === document.activeElement));
  await menu.click();
  await page.locator('#sidebar-nav a[href="#tools"]').click();
  await page.locator('#sidebar-nav').waitFor({ state: 'hidden' });
  await page.waitForFunction(() => document.activeElement?.id === 'tools-title');
  assert.ok(await page.evaluate(() => document.querySelector('#tools').getBoundingClientRect().top >=
    document.querySelector('.sidebar').getBoundingClientRect().bottom));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole('button', { name: 'Collapse sidebar' }).waitFor();
  assert.ok(await page.locator('#sidebar-nav').isVisible());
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

  await page.goto(base + '/');
  assert.match(await page.locator('#home p').innerText(), /OMNIVISION.*ASIC.*pixel layouts/);
  await page.getByRole('link', { name: 'Explore projects' }).click();
  for (const id of ['layout-automation', 'power-delivery', 'hybrid-bonding']) {
    await page.locator('#projects a[href="#' + id + '"]').click();
    assert.equal(new URL(page.url()).hash, '#' + id);
    assert.ok(await page.locator('#' + id).evaluate(el => el.getBoundingClientRect().top < innerHeight));
    await page.locator('#sidebar-nav a[href="#projects"][aria-current]').waitFor();
  }
  await page.locator('#tools').evaluate(el => el.scrollIntoView());
  await page.locator('#sidebar-nav a[href="#tools"][aria-current]').waitFor();
  assert.equal(new URL(page.url()).hash, '#hybrid-bonding');
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await page.locator('#sidebar-nav a[href="about.html"][aria-current]').waitFor();
  // Hold the module until after the browser has rendered the static form.
  let releaseModule;
  const gate = new Promise(resolve => { releaseModule = resolve; });
  await page.route('**/lab.js*', async route => {
    await gate;
    await route.continue();
  }, { times: 1 });
  await page.getByRole('link', { name: 'Reproduce this example' }).click({ noWaitAfter: true });
  const submit = page.locator('#hb-benchmark button[type=submit]');
  try {
    await submit.waitFor();
    assert.ok(await submit.isDisabled());
    assert.equal(await page.locator('.benchmark-controls :enabled:is(select, button)').count(), 0);
  } finally {
    releaseModule();
  }
  const comparison = page.locator('#hb-benchmark');
  await comparison.getByRole('button', { name: 'Run comparison' }).click();
  await page.locator('#benchmark-results').waitFor();
  const example = await downloadJSON(comparison.getByRole('button', { name: 'Export JSON' }));
  assert.deepEqual(example.inputs, { side: 20, padsPerDie: 400, pitch: 24, tolerance: 4, distribution: 'uniform', units: 'µm' });
  assert.equal(example.agrees, true);
  assert.equal(example.methods.allPairs.checks, 160000);
  assert.equal(example.methods.spatialBuckets.checks, 400);
  await page.selectOption('#benchmark-size', '60');
  await comparison.getByRole('button', { name: 'Reset', exact: true }).click();
  assert.equal(await page.locator('#benchmark-size').inputValue(), '20');
  await page.goto(base + '/research.html?example=unknown#hb-benchmark');
  assert.equal(await page.locator('#benchmark-size').inputValue(), '40');

  await page.goto(base + '/research.html#hybrid-lab');
  assert.equal(await page.locator('#benchmark-size').inputValue(), '40');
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
      await page.goto(base + '/research/adaptive-power-grid/#feed-study');
      await page.waitForFunction(headingIsVisible, '#feed-study h3');
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });

  const researchSeries = '/research/adaptive-power-grid/';
  await page.goto(base + '/research.html');
  await page.getByRole('link', { name: 'Explore Adaptive Power Grid Synthesis' }).click();
  assert.equal(new URL(page.url()).pathname, researchSeries);
  for (const id of ['001','002','003','004','004b','004c']) {
    await page.goto(base + researchSeries + 'research-' + id + '.html');
    await page.waitForURL(base + researchSeries + '#feed-study');
  }
  await page.goto(base + '/');
  assert.equal(await page.locator('#workflow').count(), 0);
  await page.getByRole('link', {name:'Inspect the top-metal paths'}).click();
  await page.waitForURL(base + researchSeries + '#top-metal');
  await page.waitForFunction(headingIsVisible, '#top-metal h2');
  const topMetal = page.locator('#top-metal');
  assert.match(await topMetal.innerText(), /8,438 via4 cuts/);
  assert.deepEqual(await topMetal.locator('img').evaluateAll(images =>
    images.map(image => image.complete && image.naturalWidth > 0)), [true, true, true]);
  assert.doesNotMatch(await page.locator('main').textContent(), /Earlier modeling|\bM[12]\b/i);
  if (artifactDirectory) {
    for (const [device, width] of [['desktop', 1440], ['mobile', 390]]) {
      await page.setViewportSize({width, height: 960});
      await page.locator('#feed-study').screenshot({
        path: join(artifactDirectory, 'research-results-' + device + '.png')
      });
    }
  }
  await topMetal.getByText('Current sharing and independent checks').click();
  const profiles = await downloadJSON(topMetal.getByText('tap records'));
  assert.equal(profiles.Central.vccd1.length, 112);
  await topMetal.getByText('Trace one supply and return path into met4').click();
  await topMetal.getByText('Reproduce the layout and resistance checks').click();
  for (const filename of ['extract.py','audit.json','loop.cir']) {
    const event = page.waitForEvent('download');
    await topMetal.locator('a[href="tt03/' + filename + '"]').click();
    const file = await event;
    assert.equal(file.suggestedFilename(),filename);
    assert.ok((await readFile(await file.path())).length > 100);
  }
  for (const width of [320,390,768,1440]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth));
  }

  if (process.env.AXE_SCRIPT) {
    const accessibilityPages = [
      { width: 1440, paths: ['/', '/about.html', '/research.html', '/experiments.html', '/notes.html',
        '/projects/pixel-array.html', '/articles/hybrid-bond-scale.html', researchSeries] },
      { width: 390, paths: ['/', '/projects/hybrid-bond.html', '/projects/smart-buffer.html',
        '/projects/pin-placement.html', '/projects/release-automation.html', '/articles/corner-stitching-drc.html',
        '/articles/analog-layout-automation.html', '/articles/hybrid-bond-scale.html', researchSeries] }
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
  assert.equal(await page.locator('h1').innerText(), 'Yongkai Zhang');
  const aboutText = await page.locator('main').innerText();
  assert.match(await page.locator('#experience').innerText(), /3 successful tape-outs[\s\S]*1 ECO project/);
  assert.match(aboutText, /40\s?nm and 65\s?nm/);
  assert.match(aboutText, /yongkaizhang3@gmail\.com/);
  assert.match(aboutText, /Chongqing University of Posts and Telecommunications/);
  assert.match(aboutText, /KU Leuven/);
  assert.equal(await page.locator('a[href^="tel:"]').count(), 0);
  assert.equal(aboutText.includes('456385120'), false);
  assert.ok(await page.locator('a[href="mailto:yongkaizhang3@gmail.com"]').count() >= 1);
  const skills = page.locator('#technical-skills');
  assert.equal(await skills.locator('dt').count(), 5);
  for (const method of ['DRC', 'LVS', 'DC IR drop', 'Spatial hashing', 'A* routing']) {
    assert.ok((await skills.textContent()).includes(method));
  }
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
  console.log('Verified ' + paths.length + ' pages at 320, 390, 768, and 1440 px in both themes, keyboard and theme controls, all eight labs, exports, downloads, note fragments, top-metal figures and data, legacy links, worker recovery, and browser error checks.');
  if (process.env.AXE_SCRIPT) console.log('Automated accessibility checks passed on desktop and mobile pages in both themes.');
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
