/** Decompose the raster into horizontal runs, merging vertically identical runs. */
export function cornerTiles(grid) {
  const tiles = [];
  let previous = new Map();
  for (const [y, row] of grid.entries()) {
    const current = new Map();
    for (let x = 0; x < row.length;) {
      const solid = Boolean(row[x]);
      let right = x + 1;
      while (right < row.length && Boolean(row[right]) === solid) right++;
      const key = [x, right, solid].join(':');
      const tile = previous.get(key) ?? { id: tiles.length, x, y, right, bottom: y, solid };
      if (!previous.has(key)) tiles.push(tile);
      tile.bottom++;
      current.set(key, tile);
      x = right;
    }
    previous = current;
  }

  const owners = grid.map(row => row.map(() => null));
  for (const tile of tiles) {
    for (let y = tile.y; y < tile.bottom; y++) {
      for (let x = tile.x; x < tile.right; x++) owners[y][x] = tile.id;
    }
  }
  const at = (x, y) => owners[y]?.[x] ?? null;
  for (const tile of tiles) {
    tile.stitches = {
      north: at(tile.right - 1, tile.y - 1),
      east: at(tile.right, tile.y),
      south: at(tile.x, tile.bottom),
      west: at(tile.x - 1, tile.bottom - 1)
    };
  }
  return { tiles, owners };
}

export function spacingViolations(rectangles, spacing, changed = null, previous = []) {
  const byId = new Map(rectangles.map(shape => [shape.id, shape]));
  const violations = previous.filter(pair => changed && pair.every(id => byId.has(id) && !changed.has(id)));
  let checks = 0;
  const edited = changed ? rectangles.filter(shape => changed.has(shape.id)) : rectangles;
  for (const a of edited) {
    for (const b of rectangles) {
      if (a.id === b.id || ((!changed || changed.has(b.id)) && a.id > b.id)) continue;
      const dx = Math.max(a.x - b.right, b.x - a.right, 0);
      const dy = Math.max(a.y - b.bottom, b.y - a.bottom, 0);
      checks++;
      if (dx * dx + dy * dy < spacing * spacing) violations.push([a.id, b.id].sort());
    }
  }
  return { violations: violations.sort((a, b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1])), checks };
}

/** Typed device incidence with fixed external ports and ordered device terminals. */
export function matchNetlists(reference, sample) {
  if (reference.devices.length !== sample.devices.length ||
      Object.keys(reference.ports).length !== Object.keys(sample.ports).length) return false;

  function bind(forward, reverse, a, b) {
    if (b === undefined || (forward.has(a) && forward.get(a) !== b) ||
        (reverse.has(b) && reverse.get(b) !== a)) return false;
    forward.set(a, b);
    reverse.set(b, a);
    return true;
  }
  const topForward = new Map();
  const topReverse = new Map();
  for (const [port, net] of Object.entries(reference.ports)) {
    if (!bind(topForward, topReverse, net, sample.ports[port])) return false;
  }

  function search(index, used, forward, reverse) {
    if (index === reference.devices.length) return true;
    const a = reference.devices[index];
    return sample.devices.some((b, i) => {
      if (used.has(i) || a.type !== b.type || a.nets.length !== b.nets.length) return false;
      const next = new Map(forward);
      const back = new Map(reverse);
      if (!a.nets.every((net, slot) => bind(next, back, net, b.nets[slot]))) return false;
      return search(index + 1, new Set([...used, i]), next, back);
    });
  }
  return search(0, new Set(), topForward, topReverse);
}

const steps = [[1, 0], [0, 1], [-1, 0], [0, -1]];

export function routeGrid({ width, height, blocked, start, end, bend, clearance }) {
  const key = (x, y, dir) => [x, y, dir].join(':');
  const distance = (x, y, target) => Math.abs(x - target[0]) + Math.abs(y - target[1]);
  const legal = (x, y) => x >= 0 && x < width && y >= 0 && y < height &&
    blocked.every(cell => distance(x, y, cell) > clearance);
  if (!legal(...start) || !legal(...end)) return { route: [], cost: null, expanded: 0 };
  const entry = { x: start[0], y: start[1], dir: -1, cost: 0, priority: distance(...start, end), parent: null };
  const queue = [entry];
  const best = new Map([[key(...start, -1), 0]]);
  let expanded = 0;

  while (queue.length) {
    queue.sort((a, b) => b.priority - a.priority);
    const current = queue.pop();
    if (best.get(key(current.x, current.y, current.dir)) !== current.cost) continue;
    expanded++;
    if (current.x === end[0] && current.y === end[1]) {
      const route = [];
      for (let node = current; node; node = node.parent) route.push([node.x, node.y]);
      return { route: route.reverse(), cost: current.cost, expanded };
    }
    for (const [dir, [dx, dy]] of steps.entries()) {
      const x = current.x + dx;
      const y = current.y + dy;
      if (!legal(x, y)) continue;
      const cost = current.cost + 1 + (current.dir !== -1 && current.dir !== dir ? bend : 0);
      const state = key(x, y, dir);
      if (cost >= (best.get(state) ?? Infinity)) continue;
      best.set(state, cost);
      queue.push({ x, y, dir, cost, priority: cost + distance(x, y, end), parent: current });
    }
  }
  return { route: [], cost: null, expanded };
}

export function compareCentroids(pattern, linear, curvature) {
  const groups = { A: [], B: [] };
  for (const [row, line] of pattern.entries()) {
    for (const [column, group] of [...line].entries()) {
      const x = column - (line.length - 1) / 2;
      const y = row - (pattern.length - 1) / 2;
      groups[group].push({ x, y, value: linear * x + curvature * x * x });
    }
  }
  const average = (group, property) => groups[group].reduce((sum, unit) => sum + unit[property], 0) / groups[group].length;
  return { a: [average('A', 'x'), average('A', 'y')], b: [average('B', 'x'), average('B', 'y')],
    mismatch: average('A', 'value') - average('B', 'value') };
}

/** Solve a linear resistor network with one fixed supply and constant-current sinks. */
export function solvePowerNetwork(nodeCount, edges, loads, supply) {
  const n = nodeCount - 1;
  const matrix = Array.from({ length: n }, () => Array(n + 1).fill(0));
  for (let i = 0; i < n; i++) matrix[i][n] = -loads[i + 1];
  for (const [a, b, resistance] of edges) {
    const conductance = 1 / resistance;
    for (const [from, to] of [[a, b], [b, a]]) {
      if (from === 0) continue;
      matrix[from - 1][from - 1] += conductance;
      if (to === 0) matrix[from - 1][n] += conductance * supply;
      else matrix[from - 1][to - 1] -= conductance;
    }
  }
  for (let column = 0; column < n; column++) {
    let pivot = column;
    for (let row = column + 1; row < n; row++) {
      if (Math.abs(matrix[row][column]) > Math.abs(matrix[pivot][column])) pivot = row;
    }
    [matrix[column], matrix[pivot]] = [matrix[pivot], matrix[column]];
    const scale = matrix[column][column];
    if (Math.abs(scale) < 1e-12) return null;
    matrix[column] = matrix[column].map(value => value / scale);
    for (let row = 0; row < n; row++) {
      if (row === column) continue;
      const factor = matrix[row][column];
      matrix[row] = matrix[row].map((value, i) => value - factor * matrix[column][i]);
    }
  }

  const volts = [supply, ...matrix.map(row => row[n])];
  const balance = loads.slice();
  for (const [a, b, resistance] of edges) {
    const current = (volts[a] - volts[b]) / resistance;
    balance[a] += current;
    balance[b] -= current;
  }
  return { volts, residual: Math.max(0, ...balance.slice(1).map(Math.abs)) };
}
