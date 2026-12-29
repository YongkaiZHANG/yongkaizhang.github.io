import { downloadJSON } from './experiments/canvas.mjs?v=64862190c0641fa7';
import { createBenchmarkRunner } from './experiments/benchmark-runner.mjs?v=777c10522c1b8645';

const lab = document.getElementById('hybrid-lab');
const controls = lab.querySelector('form');
const canvas = document.getElementById('pad-view');
const context = canvas.getContext('2d');
const summary = document.getElementById('lab-results');

let alignmentExport;

const pads = Array.from({ length: 30 }, (_, index) => {
  const localErrors = { 2: [2, 1], 12: [-3, 0], 24: [1, -3] };
  const [dx, dy] = localErrors[index] ?? [0, 0];
  return { x: index % 6 * 24, y: Math.floor(index / 6) * 24, dx, dy };
});

function drawOverlay(x, y, tolerance) {
  const projected = pads.map(pad => {
    const dx = x + pad.dx;
    const dy = y + pad.dy;
    return { ...pad, bx: pad.x + dx, by: pad.y + dy, matches: dx * dx + dy * dy <= tolerance * tolerance };
  });
  const matched = projected.filter(pad => pad.matches).length;
  const message = matched + ' matched · ' + (pads.length - matched) + ' mismatched';
  if (summary.textContent !== message) summary.textContent = message;
  alignmentExport = { modelVersion: 1, fixture: 'fixed-pad-grid', inputs: { x, y, tolerance, units: 'µm' },
    results: { matched, mismatched: pads.length - matched } };
  if (!context) return;

  const { width, height } = canvas.getBoundingClientRect();
  const density = Math.min(devicePixelRatio, 2);
  canvas.width = Math.round(width * density);
  canvas.height = Math.round(height * density);
  context.setTransform(density, 0, 0, density, 0, 0);
  const scale = Math.min(width / 176, height / 152);
  context.translate((width - 120 * scale) / 2, (height + 96 * scale) / 2);
  context.scale(scale, -scale);
  context.lineWidth = 1 / scale;

  for (const pad of projected) {
    context.fillStyle = '#86cec826';
    context.strokeStyle = '#86cec8';
    context.fillRect(pad.x - 6, pad.y - 6, 12, 12);
    context.strokeRect(pad.x - 6, pad.y - 6, 12, 12);

    context.strokeStyle = pad.matches ? '#ffd298' : '#ff9a99';
    context.beginPath();
    context.moveTo(pad.x, pad.y);
    context.lineTo(pad.bx, pad.by);
    context.stroke();
    context.fillStyle = pad.matches ? '#ffd298b0' : '#ff9a99c0';
    context.beginPath();
    context.arc(pad.bx, pad.by, 4, 0, Math.PI * 2);
    context.fill();
    context.stroke();
    if (!pad.matches) {
      context.strokeStyle = '#251f22';
      context.beginPath();
      context.moveTo(pad.bx - 3, pad.by - 3);
      context.lineTo(pad.bx + 3, pad.by + 3);
      context.moveTo(pad.bx - 3, pad.by + 3);
      context.lineTo(pad.bx + 3, pad.by - 3);
      context.stroke();
    }
  }
}

function updateOverlay() {
  const x = controls.elements.x.valueAsNumber;
  const y = controls.elements.y.valueAsNumber;
  const tolerance = controls.elements.tolerance.valueAsNumber;
  document.getElementById('x-value').value = x + ' µm';
  document.getElementById('y-value').value = y + ' µm';
  document.getElementById('tolerance-value').value = tolerance + ' µm';
  drawOverlay(x, y, tolerance);
}

controls.addEventListener('input', updateOverlay);
controls.querySelector('[data-export]').addEventListener('click', () =>
  downloadJSON('hybrid-pad-alignment.json', alignmentExport));
controls.addEventListener('reset', () => requestAnimationFrame(updateOverlay));
new ResizeObserver(updateOverlay).observe(canvas);
updateOverlay();

const benchmarkForm = document.querySelector('.benchmark-controls');
const runButton = benchmarkForm.querySelector('button[type="submit"]');
const exportButton = benchmarkForm.querySelector('[data-export]');
const cancelButton = benchmarkForm.querySelector('[data-cancel]');
const benchmarkStatus = document.getElementById('benchmark-status');
const table = document.getElementById('benchmark-results');
let currentResult;


function readBenchmarkInputs() {
  const { size, pitch, searchTolerance, distribution } = benchmarkForm.elements;
  return { side: Number(size.value), pitch: Number(pitch.value), tolerance: Number(searchTolerance.value), distribution: distribution.value };
}

function updateBenchmarkControls() {
  const { size, distribution } = benchmarkForm.elements;
  const bounded = distribution.value === 'coincident';
  for (const option of size.options) option.disabled = bounded && option.value !== '20';
  if (bounded) size.value = '20';
  currentResult = undefined;
  exportButton.disabled = true;
  table.hidden = true;
  benchmarkStatus.textContent = bounded ?
    'Coincident pads are limited to 400 per die to keep the result size bounded.' : 'Run the benchmark with the selected inputs.';
}
// Only the named example changes defaults. Reset returns to the linked fixture.
if (new URLSearchParams(location.search).get('example') === 'grid-400') {
  const fixture = { size: '20', pitch: '24', distribution: 'uniform', searchTolerance: '4' };
  for (const [name, value] of Object.entries(fixture)) {
    const field = benchmarkForm.elements.namedItem(name);
    for (const option of field.options) option.defaultSelected = option.value === value;
    field.value = value;
  }
  benchmarkStatus.textContent = 'Homepage example loaded. Run comparison to check for 160,000 and 400 distance checks.';
} else {
  updateBenchmarkControls();
}
benchmarkForm.addEventListener('change', updateBenchmarkControls);
benchmarkForm.addEventListener('reset', () => requestAnimationFrame(updateBenchmarkControls));
exportButton.addEventListener('click', () => {
  if (currentResult) downloadJSON('hybrid-bond-benchmark.json', currentResult);
});

function setBusy(busy) {
  for (const element of benchmarkForm.querySelectorAll('select, button[type=submit], button[type=reset]')) element.disabled = busy;
  cancelButton.disabled = !busy;
}

function timingSummary(samples, key) {
  const values = samples.map(sample => sample[key]).sort((a, b) => a - b);
  const format = time => time < .05 ? '<0.05' : time.toFixed(2);
  return format(values[2]) + ' (' + format(values[0]) + '–' + format(values[4]) + ')';
}

function showBenchmark(inputs, result) {
  if (!result.agrees) throw new Error('The methods returned different pad pairs for this fixture.');
  for (const [prefix, method] of Object.entries({ all: result.methods.allPairs, bucket: result.methods.spatialBuckets })) {
    document.getElementById(prefix + '-checks').textContent = method.checks.toLocaleString();
    document.getElementById(prefix + '-time').textContent = timingSummary(method.samples, 'totalMs');
    document.getElementById(prefix + '-query').textContent = timingSummary(method.samples, 'queryMs');
    if (prefix === 'bucket') document.getElementById(prefix + '-index').textContent = timingSummary(method.samples, 'indexMs');
  }
  const ratio = result.methods.allPairs.checks / result.methods.spatialBuckets.checks;
  const comparison = Number.isFinite(ratio) ? ' All-pairs search performed ' +
    ratio.toLocaleString(undefined, { maximumFractionDigits: 1 }) + ' times as many distance checks.' :
    ' Spatial bucketing found no candidates to check.';
  benchmarkStatus.textContent = 'Both methods found the same ' + result.matchCount.toLocaleString() + ' pad pairs.' + comparison;
  currentResult = { modelVersion: result.version, inputs: { ...inputs, units: 'µm', padsPerDie: inputs.side ** 2 }, ...result };
  exportButton.disabled = false;
  table.hidden = false;
}

const runner = createBenchmarkRunner({
  createWorker: () => new Worker(new URL('./experiments/benchmark-worker.mjs?v=17d9600f1169e216', import.meta.url), { type: 'module' }),
  onResult: showBenchmark,
  onFinish(error) {
    if (error) benchmarkStatus.textContent = error;
    const restoreFocus = document.activeElement === cancelButton || document.activeElement === document.body;
    setBusy(false);
    if (restoreFocus) runButton.focus({ preventScroll: true });
  }
});
cancelButton.addEventListener('click', () => runner.cancel());
window.addEventListener('pagehide', () => runner.cancel());

benchmarkForm.addEventListener('submit', event => {
  event.preventDefault();
  if (runner.busy) return;
  const inputs = readBenchmarkInputs();
  currentResult = undefined;
  exportButton.disabled = true;
  table.hidden = true;
  setBusy(true);
  benchmarkStatus.textContent = 'Measuring both search methods…';
  runner.start(inputs);
});
// Never allow native form submission while the module graph is loading.
setBusy(false);
