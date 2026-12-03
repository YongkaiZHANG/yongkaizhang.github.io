import { benchmark } from './experiments/hybrid.mjs';

const lab = document.getElementById('hybrid-lab');
const controls = lab.querySelector('form');
const canvas = document.getElementById('pad-view');
const context = canvas.getContext('2d');
const summary = document.getElementById('lab-results');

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
  summary.textContent = matched + ' matched · ' + (pads.length - matched) + ' mismatched';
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
controls.addEventListener('reset', () => requestAnimationFrame(updateOverlay));
new ResizeObserver(updateOverlay).observe(canvas);
updateOverlay();

const benchmarkForm = document.querySelector('.benchmark-controls');
const runButton = benchmarkForm.querySelector('button');
const benchmarkStatus = document.getElementById('benchmark-status');
const table = document.getElementById('benchmark-results');

benchmarkForm.addEventListener('submit', event => {
  event.preventDefault();
  const side = Number(benchmarkForm.elements.size.value);
  const pitch = Number(benchmarkForm.elements.pitch.value);
  const tolerance = Number(benchmarkForm.elements.searchTolerance.value);
  runButton.disabled = true;
  table.hidden = true;
  benchmarkStatus.textContent = 'Measuring both search methods…';
  // Let the browser render the status before starting the synchronous measurements.
  requestAnimationFrame(() => setTimeout(() => {
    try {
      const { measures, agrees, matchCount } = benchmark(side, pitch, tolerance);
      if (!agrees) {
        benchmarkStatus.textContent = 'The methods returned different pad pairs for this fixture.';
        return;
      }

      ['all', 'bucket'].forEach((id, i) => {
        const { result, times } = measures[i];
        const median = times.sort((a, b) => a - b)[2];
        document.getElementById(id + '-checks').textContent = result.checks.toLocaleString();
        document.getElementById(id + '-time').textContent = median < .05 ? '< 0.05 ms' : median.toFixed(2) + ' ms';
      });

      const ratio = measures[0].result.checks / measures[1].result.checks;
      const comparison = Number.isFinite(ratio) ? ' All-pairs search performed ' + ratio.toLocaleString(undefined, { maximumFractionDigits: 1 }) + ' times as many distance checks.' : ' Spatial bucketing found no candidates to check.';
      benchmarkStatus.textContent = 'Both methods found the same ' + matchCount.toLocaleString() +
        ' pad pairs.' + comparison;
      table.hidden = false;
    } catch {
      benchmarkStatus.textContent = 'The benchmark could not complete. Try running it again.';
    } finally {
      runButton.disabled = false;
    }
  }, 0));
});
