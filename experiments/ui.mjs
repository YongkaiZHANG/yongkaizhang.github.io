import { cornerTiles, spacingViolations, matchNetlists, routeGrid, compareCentroids, solvePowerNetwork } from './models.mjs';
import { routingFixture, spacingFixture, referenceNetlist, sampleNetlist, centroidPatterns } from './fixtures.mjs';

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
  corners(ctx, { edit }) {
    const gridRows = Array.from({ length: 7 }, (_, y) => Array.from({ length: 11 }, (_, x) =>
      (x >= 2 && x < 5 + edit && y >= 1 && y < 3) || (x >= 6 && x < 9 && y >= 4 && y < 6)));
    const { tiles } = cornerTiles(gridRows);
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
  drc(ctx, { offset, minimum }) {
    const changed = new Set(['B']);
    const after = spacingFixture.map(shape => shape.id === 'B'
      ? { ...shape, x: shape.x + offset, right: shape.right + offset } : shape);
    const previous = spacingViolations(spacingFixture, minimum);
    const incremental = spacingViolations(after, minimum, changed, previous.violations);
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
      label(ctx, shape.id, x + w / 2, y + h / 2);
    }
    const agrees = JSON.stringify(incremental.violations) === JSON.stringify(full.violations);
    const pairs = incremental.violations.map(pair => pair.join('–')).join(', ') || 'none';
    return 'Violating pairs: ' + pairs + '. ' + incremental.checks + ' distance checks for the edit, ' +
      full.checks + ' for a full scan. ' + (agrees ? 'Pair sets agree.' : 'Pair sets differ.');
  },
  lvs(ctx, { variant }) {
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
    return matchNetlists(referenceNetlist, candidate) ?
      'Match. A port-preserving one-to-one net and device mapping exists.' :
      'Mismatch. No mapping preserves external ports, device types, and ordered terminals.';
  },
  routing(ctx, { clearance, bend }) {
    const settings = { ...routingFixture, clearance, bend };
    const { width, height, blocked, start, end } = settings;
    const { route, cost, expanded } = routeGrid(settings);
    const pos = ([x, y]) => [83 + x * 40, 20 + y * 40];
    grid(ctx, width, height, 40, 83, 20);
    const blockedCells = new Set(blocked.map(cell => cell.join()));
    for (let x = 0; x < width; x++) {
      for (let y = 0; y < height; y++) {
        const [px, py] = pos([x, y]);
        if (blockedCells.has([x, y].join())) rectangle(ctx, px, py, 40, 40, '#864854', palette.pink);
        else if (blocked.some(([bx, by]) => Math.abs(x - bx) + Math.abs(y - by) <= clearance)) {
          rectangle(ctx, px, py, 40, 40, '#513a3c', palette.grid);
        }
      }
    }
    const center = cell => pos(cell).map(value => value + 20);
    ctx.lineWidth = 5;
    for (const [i, cell] of route.slice(1).entries()) line(ctx, center(route[i]), center(cell), palette.mint);
    ctx.lineWidth = 1;
    label(ctx, 'S', ...center(start), palette.orange);
    label(ctx, 'T', ...center(end), palette.orange);
    return cost === null ? 'No route under these constraints. ' + expanded + ' states expanded.' :
      (route.length - 1) + ' steps, total cost ' + cost + ', ' + expanded + ' states expanded.';
  },
  centroid(ctx, { pattern, gradient, quadratic }) {
    const units = centroidPatterns[pattern];
    const result = compareCentroids(units, gradient, quadratic);
    const step = 88;
    for (const [row, line] of units.entries()) {
      for (const [col, group] of [...line].entries()) {
        const x = 320 + (col - (line.length - 1) / 2) * step;
        const y = 162 + (row - (units.length - 1) / 2) * step;
        rectangle(ctx, x - 39, y - 39, 78, 78, group === 'A' ? '#375e57' : '#785037', palette.pale);
        label(ctx, group, x, y, palette.pale, 25);
      }
    }
    label(ctx, 'A centroid (' + result.a.join(', ') + ')', 162, 282, palette.mint);
    label(ctx, 'B centroid (' + result.b.join(', ') + ')', 478, 282, palette.orange);
    return 'A mean minus B mean: ' + result.mismatch.toFixed(2) + ' model units. Centroids ' +
      (result.a.every((v, i) => v === result.b[i]) ? 'coincide.' : 'differ.');
  },
  ir(ctx, { load, resistance, mesh }) {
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
    return 'Worst drop: ' + (1000 * (1 - Math.min(...result.volts))).toFixed(2) +
      ' mV. Max KCL residual at solved nodes: ' + result.residual.toExponential(1) + ' A.';
  }
};

for (const section of document.querySelectorAll('[data-experiment]')) {
  const form = section.querySelector('form');
  const canvas = section.querySelector('canvas');
  const context = canvas.getContext('2d');
  const output = section.querySelector('[role="status"]');
  const draw = drawings[section.dataset.experiment];
  const update = () => {
    const inputs = Object.fromEntries([...form.elements].filter(control => control.name).map(control =>
      [control.name, control.type === 'range' ? control.valueAsNumber : control.value]));
    for (const marker of form.querySelectorAll('output')) marker.value = inputs[marker.dataset.value];
    rectangle(context, 0, 0, canvas.width, canvas.height, palette.background);
    output.textContent = draw(context, inputs);
  };
  form.addEventListener('input', update);
  form.addEventListener('submit', event => event.preventDefault());
  update();
}
