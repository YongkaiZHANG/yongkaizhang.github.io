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

function withinTolerance(a, b, limitSquared) {
  const x = a.x - b.x;
  const y = a.y - b.y;
  return x * x + y * y <= limitSquared;
}

function allPairs(dieA, dieB, tolerance) {
  const matches = [];
  const limitSquared = tolerance * tolerance;
  for (let i = 0; i < dieA.length; i++) {
    for (let j = 0; j < dieB.length; j++) {
      if (withinTolerance(dieA[i], dieB[j], limitSquared)) matches.push(i * dieB.length + j);
    }
  }
  return { matches, checks: dieA.length * dieB.length };
}

function spatialBuckets(dieA, dieB, tolerance) {
  const cellSize = tolerance || 1;
  const limitSquared = tolerance * tolerance;
  const cellFor = coordinate => Math.floor(coordinate / cellSize);
  const buckets = new Map();
  for (let j = 0; j < dieB.length; j++) {
    const { x, y } = dieB[j];
    const key = cellFor(x) + ',' + cellFor(y);
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(j);
  }

  const matches = [];
  let checks = 0;
  for (let i = 0; i < dieA.length; i++) {
    const a = dieA[i];
    for (let y = cellFor(a.y - tolerance); y <= cellFor(a.y + tolerance); y++) {
      for (let x = cellFor(a.x - tolerance); x <= cellFor(a.x + tolerance); x++) {
        const bucket = buckets.get(x + ',' + y);
        if (!bucket) continue;
        checks += bucket.length;
        for (const j of bucket) {
          if (withinTolerance(a, dieB[j], limitSquared)) matches.push(i * dieB.length + j);
        }
      }
    }
  }
  return { matches, checks };
}

function syntheticDies(side) {
  const dieA = Array.from({ length: side * side }, (_, i) => ({
    x: (i % side) * 24,
    y: Math.floor(i / side) * 24
  }));
  const dieB = dieA.map(({ x, y }, i) => ({
    x: x + (i % 7) - 3,
    y: y + ((Math.floor(i / 7) + i) % 7) - 3
  }));
  return [dieA, dieB];
}

function benchmark(side) {
  const args = [...syntheticDies(side), 4];
  const methods = [allPairs, spatialBuckets];
  const measures = methods.map(method => ({ result: method(...args), times: [] }));
  for (let sample = 0; sample < 5; sample++) {
    for (const [i, method] of methods.entries()) {
      const start = performance.now();
      measures[i].result = method(...args);
      measures[i].times.push(performance.now() - start);
    }
  }

  const expected = measures[0].result.matches;
  const actual = measures[1].result.matches.sort((a, b) => a - b);
  const agrees = expected.length === actual.length && expected.every((pair, i) => pair === actual[i]);
  return { measures, agrees, matchCount: expected.length };
}

const benchmarkForm = document.querySelector('.benchmark-controls');
const runButton = benchmarkForm.querySelector('button');
const benchmarkStatus = document.getElementById('benchmark-status');
const table = document.getElementById('benchmark-results');

benchmarkForm.addEventListener('submit', event => {
  event.preventDefault();
  const side = Number(benchmarkForm.elements.size.value);
  runButton.disabled = true;
  table.hidden = true;
  benchmarkStatus.textContent = 'Measuring both search methods…';
  // Let the browser render the status before starting the synchronous measurements.
  requestAnimationFrame(() => setTimeout(() => {
    try {
      const { measures, agrees, matchCount } = benchmark(side);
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
      benchmarkStatus.textContent = 'Both methods found the same ' + matchCount.toLocaleString() +
        ' pad pairs. All-pairs search performed ' + ratio.toLocaleString(undefined, { maximumFractionDigits: 1 }) +
        ' times as many distance checks.';
      table.hidden = false;
    } catch {
      benchmarkStatus.textContent = 'The benchmark could not complete. Try running it again.';
    } finally {
      runButton.disabled = false;
    }
  }, 0));
});
