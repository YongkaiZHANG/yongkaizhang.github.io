import { resizeCanvas, downloadJSON } from './canvas.mjs?v=af7e3ac49b58ba75';
import { cornerTiles, spacingViolations, updateSpacing, matchNetlists, routeGrid, compareCentroids, solvePowerNetwork } from './models.mjs?v=ab42ee4a6f88e4ae';
import { routingFixture, spacingFixture, referenceNetlist, sampleNetlist, centroidPatterns } from './fixtures.mjs?v=282f90e7c05cdb5b';

const palette = {
  background: '#251f22', grid: '#51474a', orange: '#ffb378',
  mint: '#8fdbca', pink: '#ffa8b2', pale: '#f9eee2', muted: '#c4ad9e'
};

function rectangle(ctx, x, y, w, h, color, edge = palette.background) {
  ctx.fillStyle = color;
  ctx.fillRect(x, y, w, h);
  ctx.strokeStyle = edge;
  ctx.strokeRect(x, y, w, h);
}

function label(ctx, text, x, y, color = palette.pale, size = 16) {
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.font = '600 ' + size + 'px system-ui';
  ctx.fillStyle = color;
  ctx.fillText(text, x, y);
}

function line(ctx, a, b, color = palette.pale) {
  ctx.strokeStyle = color;
  ctx.beginPath();
  ctx.moveTo(...a);
  ctx.lineTo(...b);
  ctx.stroke();
}

function grid(ctx, width, height, size, left, top) {
  for (let x = 0; x < width; x++) {
    for (let y = 0; y < height; y++) {
      rectangle(ctx, left + x * size, top + y * size, size, size, palette.background, palette.grid);
    }
  }
}

const drawings = {
  corners(ctx, { edit }, results) {
    const gridRows = Array.from({ length: 7 }, (_, y) => Array.from({ length: 11 }, (_, x) =>
      (x >= 2 && x < 5 + edit && y >= 1 && y < 3) || (x >= 6 && x < 9 && y >= 4 && y < 6)));
    const { tiles } = cornerTiles(gridRows);
    results.tiles = tiles;
    const origin = [83, 33];
    const scale = 43;
    const center = tile => [origin[0] + (tile.x + tile.right) * scale / 2, origin[1] + (tile.y + tile.bottom) * scale / 2];
    const selected = tiles.find(tile => tile.solid);
    for (const tile of tiles) {
      const [x, y] = center(tile);
      rectangle(ctx, origin[0] + tile.x * scale, origin[1] + tile.y * scale,
        (tile.right - tile.x) * scale, (tile.bottom - tile.y) * scale, tile === selected ? '#b0623a' :
        tile.solid ? '#426b65' : '#352e33', palette.muted);
      label(ctx, 'T' + tile.id, x, y - 10, palette.pale, 14);
    }
    const source = center(selected);
    ctx.setLineDash([5, 5]);
    for (const target of Object.values(selected.stitches)) {
      if (target !== null) line(ctx, source, center(tiles[target]), palette.orange);
    }
    ctx.setLineDash([]);
    const neighbors = Object.entries(selected.stitches).map(([dir, id]) => dir + ' ' + (id === null ? 'boundary' : 'T' + id));
    return tiles.length + ' tiles. Orange tile T' + selected.id + ' stitches to ' + neighbors.join(', ') + '.';
  },
  drc(ctx, { offset, minimum }, results) {
    const after = spacingFixture.map(shape => shape.id === 'B'
      ? { ...shape, x: shape.x + offset, right: shape.right + offset } : shape);
    const previous = spacingViolations(spacingFixture, minimum);
    const incremental = updateSpacing(after, minimum, previous);
    const full = spacingViolations(after, minimum);
    const bad = new Set(incremental.violations.flat());
    const size = 42;
    grid(ctx, 12, 8, size, 68, 12);
    for (const shape of after) {
      const x = 68 + shape.x * size;
      const y = 12 + shape.y * size;
      const w = (shape.right - shape.x) * size;
      const h = (shape.bottom - shape.y) * size;
      rectangle(ctx, x, y, w, h, bad.has(shape.id) ? '#954853' : '#345c57', shape.id === 'B' ? palette.orange : palette.pale);
      label(ctx, shape.id + (bad.has(shape.id) ? ' !' : ''), x + w / 2, y + h / 2);
    }
    const agrees = JSON.stringify(incremental.violations) === JSON.stringify(full.violations);
    const pairs = incremental.violations.map(pair => pair.join('–')).join(', ') || 'none';
    Object.assign(results, { violations: incremental.violations, incrementalChecks: incremental.checks, fullChecks: full.checks, agrees });
    return 'Violating pairs: ' + pairs + '. ' + incremental.checks + ' distance checks for the edit, ' +
      full.checks + ' for a full scan. ' + (agrees ? 'Pair sets agree.' : 'Pair sets differ.');
  },
  lvs(ctx, { variant }, results) {
    const candidate = sampleNetlist(variant);
    const draw = (netlist, y, caption) => {
      label(ctx, caption, 320, y - 43, palette.pale, 20);
      for (const [i, device] of netlist.devices.entries()) {
        const x = 126 + i * 194;
        rectangle(ctx, x - 24, y - 24, 48, 48, '#4d3447', palette.pink);
        label(ctx, device.type, x, y);
        for (const [slot, net] of device.nets.entries()) {
          const px = x + (slot === 0 ? -64 : 64);
          line(ctx, [x + (slot === 0 ? -24 : 24), y], [px, y], palette.mint);
          label(ctx, net, px, y + 22, palette.mint, 13);
        }
      }
    };
    draw(referenceNetlist, 100, 'Schematic');
    draw(candidate, 254, 'Extracted fixture');
    const matches = matchNetlists(referenceNetlist, candidate);
    Object.assign(results, { matches, schematic: referenceNetlist, extracted: candidate });
    return matches ?
      'Match. A port-preserving one-to-one net and device mapping exists.' :
      'Mismatch. No mapping preserves external ports, device types, and ordered terminals.';
  },
  routing(ctx, { clearance, bend }, results) {
    const settings = { ...routingFixture, clearance, bend };
    const { width, height, blocked, start, end } = settings;
    const { route, cost, expanded } = routeGrid(settings);
    const pos = ([x, y]) => [83 + x * 40, 20 + y * 40];
    grid(ctx, width, height, 40, 83, 20);
    const blockedCells = new Set(blocked.map(cell => cell.join()));
    for (let x = 0; x < width; x++) {
      for (let y = 0; y < height; y++) {
        const [px, py] = pos([x, y]);
        if (blockedCells.has([x, y].join())) {
          rectangle(ctx, px, py, 40, 40, '#864854', palette.pink);
          label(ctx, '×', px + 20, py + 20);
        } else if (blocked.some(([bx, by]) => Math.abs(x - bx) + Math.abs(y - by) <= clearance)) {
          rectangle(ctx, px, py, 40, 40, '#513a3c', palette.grid);
          label(ctx, '·', px + 20, py + 20);
        }
      }
    }
    const center = cell => pos(cell).map(value => value + 20);
    ctx.lineWidth = 5;
    for (const [i, cell] of route.slice(1).entries()) line(ctx, center(route[i]), center(cell), palette.mint);
    ctx.lineWidth = 1;
    label(ctx, 'S', ...center(start), palette.orange);
    label(ctx, 'T', ...center(end), palette.orange);
    Object.assign(results, { route, cost, expanded });
    return cost === null ? 'No route under these constraints. ' + expanded + ' states expanded.' :
      (route.length - 1) + ' steps, total cost ' + cost + ', ' + expanded + ' states expanded.';
  },
  centroid(ctx, { pattern, gradient, gradientY, quadratic, weight }, results) {
    const units = centroidPatterns[pattern];
    const weights = units.map((row, i) => [...row].map((_, j) => i === 0 && j === 0 ? Number(weight) : 1));
    const result = compareCentroids(units, [gradient, gradientY], quadratic, weights);
    Object.assign(results, result);
    const step = 88;
    for (const [row, line] of units.entries()) {
      for (const [col, group] of [...line].entries()) {
        const x = 320 + (col - (line.length - 1) / 2) * step;
        const y = 162 + (row - (units.length - 1) / 2) * step;
        rectangle(ctx, x - 39, y - 39, 78, 78, group === 'A' ? '#375e57' : '#785037', palette.pale);
        label(ctx, weights[row][col] > 1 ? group + ' ×2' : group, x, y, palette.pale, 21);
      }
    }
    const pair = point => point.map(value => Number(value.toFixed(2))).join(', ');
    label(ctx, 'A centroid (' + pair(result.a) + ')', 162, 282, palette.mint);
    label(ctx, 'B centroid (' + pair(result.b) + ')', 478, 282, palette.orange);
    return 'A mean minus B mean: ' + result.mismatch.toFixed(2) + ' model units. Centroids ' +
      (result.a.every((v, i) => v === result.b[i]) ? 'coincide.' : 'differ.');
  },
  ir(ctx, { load, resistance, mesh }, results) {
    const amps = load / 1000;
    const edges = [[0, 1, resistance], [1, 2, resistance], [1, 3, resistance]];
    if (mesh === 'enabled') edges.push([0, 2, resistance]);
    const result = solvePowerNetwork(4, edges, [0, 0, amps, amps], 1);
    const points = [[101, 175], [305, 175], [521, 70], [521, 280]];
    for (const [a, b] of edges) line(ctx, points[a], points[b], palette.orange);
    for (const [i, [x, y]] of points.entries()) {
      rectangle(ctx, x - 51, y - 30, 102, 60, i === 0 ? '#3d655c' : '#4d3447', palette.pale);
      label(ctx, i === 0 ? 'Supply' : 'Node ' + i, x, y - 10);
      label(ctx, result.volts[i].toFixed(4) + ' V', x, y + 12, palette.mint);
    }
    const worstDropMv = 1000 * Math.max(...result.drops);
    Object.assign(results, { ...result, worstDropMv });
    return 'Worst drop: ' + worstDropMv.toFixed(2) +
      ' mV. Max KCL residual at solved nodes: ' + result.residual.toExponential(1) + ' A.';
  }
};

const modelVersions = { corners: 1, drc: 2, lvs: 2, routing: 1, centroid: 2, ir: 2 };

for (const section of document.querySelectorAll('[data-experiment]')) {
  const form = section.querySelector('form');
  const canvas = section.querySelector('canvas');
  const context = canvas.getContext('2d');
  if (!context) continue;
  const output = section.querySelector('[role="status"]');
  const model = section.dataset.experiment;
  const draw = drawings[model];
  let exportData;
  const update = () => {
    const inputs = Object.fromEntries([...form.elements].filter(control => control.name).map(control =>
      [control.name, control.type === 'range' ? control.valueAsNumber : control.value]));
    for (const marker of form.querySelectorAll('output')) marker.value = inputs[marker.dataset.value];
    resizeCanvas(canvas, context, 640, 360);
    rectangle(context, 0, 0, 640, 360, palette.background);
    const results = {};
    const summary = draw(context, inputs, results);
    if (output.textContent !== summary) output.textContent = summary;
    exportData = { experiment: section.id, modelVersion: modelVersions[model], inputs, results };
  };
  form.addEventListener('input', update);
  form.addEventListener('reset', () => requestAnimationFrame(update));
  form.querySelector('[data-export]').addEventListener('click', () =>
    downloadJSON(section.id + '.json', exportData));
  new ResizeObserver(update).observe(canvas);
  update();
}
