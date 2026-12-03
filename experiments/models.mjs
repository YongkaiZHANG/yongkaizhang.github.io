/** Decompose the raster into horizontal runs, merging vertically identical runs. */
export function cornerTiles(grid) {
  if (!Array.isArray(grid) || grid.some(row => !Array.isArray(row) || row.length !== grid[0].length ||
      row.some(cell => ![0, 1, false, true].includes(cell)))) {
    throw new RangeError('Corner tiles require a rectangular binary raster');
  }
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

function checkSpacing(rectangles, spacing, changed, previous) {
  const byId = new Map(rectangles.map(shape => [shape.id, shape]));
  const violations = previous.filter(pair => changed && pair.every(id => byId.has(id) && !changed.has(id)));
  let checks = 0;
  const edited = changed ? rectangles.filter(shape => changed.has(shape.id)) : rectangles;
  for (const a of edited) {
    for (const b of rectangles) {
      if (a.id === b.id || ((!changed || changed.has(b.id)) && a.id > b.id)) continue;
      const gapX = Math.max(a.x - b.right, b.x - a.right);
      const gapY = Math.max(a.y - b.bottom, b.y - a.bottom);
      const dx = Math.max(gapX, 0);
      const dy = Math.max(gapY, 0);
      checks++;
      if ((gapX < 0 && gapY < 0) || Math.hypot(dx, dy) < spacing) {
        violations.push([a.id, b.id].sort());
      }
    }
  }
  return { violations: violations.sort((a, b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1])), checks };
}

export function spacingViolations(rectangles, spacing) {
  return updateSpacing(rectangles, spacing);
}

export function updateSpacing(rectangles, spacing, previous = null) {
  if (!Array.isArray(rectangles) || rectangles.some(shape => typeof shape?.id !== 'string' || !shape.id ||
      ![shape.x, shape.y, shape.right, shape.bottom].every(Number.isFinite) || shape.x >= shape.right || shape.y >= shape.bottom)) {
    throw new RangeError('Rectangles require string IDs, finite bounds, and positive area');
  }
  const signatures = new Map(rectangles.map(({ id, x, y, right, bottom }) => [id, [x, y, right, bottom].join(',')]));
  if (signatures.size !== rectangles.length) throw new RangeError('Rectangle IDs must be unique');
  if (!Number.isFinite(spacing) || spacing < 0) throw new RangeError('Spacing must be nonnegative and finite');
  const usePrevious = previous?.spacing === spacing;
  // Deleted IDs are filtered out of the cached findings by checkSpacing.
  const changed = usePrevious ? new Set([...signatures].filter(([id, bounds]) =>
    previous.signatures.get(id) !== bounds).map(([id]) => id)) : null;
  const before = usePrevious ? previous.violations : [];
  return { ...checkSpacing(rectangles, spacing, changed, before), spacing, signatures };
}

/** Typed device incidence with fixed external ports and ordered device terminals. */
export function matchNetlists(reference, sample) {
  const isName = value => typeof value === 'string' && value.length > 0;
  for (const netlist of [reference, sample]) {
    if (!netlist?.ports || typeof netlist.ports !== 'object' || Array.isArray(netlist.ports) ||
        !Object.values(netlist.ports).every(isName) || !Array.isArray(netlist.devices) ||
        netlist.devices.some(device => !isName(device?.type) || !Array.isArray(device.nets) ||
          device.nets.length === 0 || !device.nets.every(isName))) {
      throw new RangeError('Netlists require named ports, typed devices, and ordered named terminals');
    }
  }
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
    if (!Object.hasOwn(sample.ports, port) || !bind(topForward, topReverse, net, sample.ports[port])) return false;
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
  const gridPoint = point => Array.isArray(point) && point.length === 2 && point.every(Number.isSafeInteger);
  const inBounds = (x, y) => x >= 0 && x < width && y >= 0 && y < height;
  if (![width, height].every(value => Number.isSafeInteger(value) && value > 0) ||
      ![bend, clearance].every(value => Number.isFinite(value) && value >= 0) ||
      !Number.isFinite(width * height * 4 * (1 + bend)) ||
      !gridPoint(start) || !gridPoint(end) || !Array.isArray(blocked) ||
      blocked.some(point => !gridPoint(point) || !inBounds(...point))) {
    throw new RangeError('Routing requires an integer grid, valid obstacles, and nonnegative finite costs');
  }
  const key = (x, y, dir) => [x, y, dir].join(':');
  const distance = (x, y, target) => Math.abs(x - target[0]) + Math.abs(y - target[1]);
  const legal = (x, y) => inBounds(x, y) &&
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

export function compareCentroids(pattern, linear, curvature, weights = []) {
  const gradient = typeof linear === 'number' ? [linear, 0] : linear;
  if (!Array.isArray(gradient) || gradient.length !== 2 || ![...gradient, curvature].every(Number.isFinite) ||
      !Array.isArray(pattern) || pattern.length === 0 || pattern.some(row =>
        typeof row !== 'string' || row.length !== pattern[0].length || !/^[AB]+$/.test(row)) ||
      !pattern.some(row => row.includes('A')) || !pattern.some(row => row.includes('B')) ||
      !Array.isArray(weights) || weights.length > pattern.length || weights.some(row =>
        !Array.isArray(row) || row.length > pattern[0].length)) {
    throw new RangeError('Centroid inputs require a rectangular A/B pattern, numeric coefficients, and aligned weights');
  }
  const [gx, gy] = gradient;
  const groups = { A: [], B: [] };
  for (const [row, line] of pattern.entries()) {
    for (const [column, group] of [...line].entries()) {
      const x = column - (line.length - 1) / 2;
      const y = row - (pattern.length - 1) / 2;
      const weight = weights[row]?.[column] === undefined ? 1 : weights[row][column];
      if (!Number.isFinite(weight) || weight <= 0) throw new RangeError('Device weights must be positive and finite');
      groups[group].push({ x, y, weight, value: gx * x + gy * y + curvature * x * x });
    }
  }
  const average = (group, property) => {
    const units = groups[group];
    return units.reduce((sum, unit) => sum + unit[property] * unit.weight, 0) /
      units.reduce((sum, unit) => sum + unit.weight, 0);
  };
  const result = { a: [average('A', 'x'), average('A', 'y')], b: [average('B', 'x'), average('B', 'y')],
    mismatch: average('A', 'value') - average('B', 'value') };
  if (![...result.a, ...result.b, result.mismatch].every(Number.isFinite)) {
    throw new RangeError('Centroid inputs exceed numeric precision limits');
  }
  return result;
}

/** Solve a linear resistor network with one fixed supply and constant-current sinks. */
export function solvePowerNetwork(nodeCount, edges, loads, supply) {
  const node = value => Number.isInteger(value) && value >= 0 && value < nodeCount;
  if (!Number.isInteger(nodeCount) || nodeCount < 1 || !Number.isFinite(supply) ||
      !Array.isArray(loads) || loads.length !== nodeCount || !Array.from(loads).every(Number.isFinite) ||
      !Array.isArray(edges) || edges.some(edge =>
        !Array.isArray(edge) || edge.length !== 3 || !node(edge[0]) || !node(edge[1]) || edge[0] === edge[1] ||
        !Number.isFinite(edge[2]) || edge[2] <= 0 || !Number.isFinite(1 / edge[2]))) {
    throw new RangeError('Invalid network nodes, loads, supply, or resistance');
  }
  const n = nodeCount - 1;
  const matrix = Array.from({ length: n }, () => Array(n + 1).fill(0));
  // Solve the voltage drops relative to the supply, so node 0 has known drop zero.
  for (let i = 0; i < n; i++) matrix[i][n] = loads[i + 1];
  for (const [a, b, resistance] of edges) {
    const conductance = 1 / resistance;
    for (const [from, to] of [[a, b], [b, a]]) {
      if (from === 0) continue;
      matrix[from - 1][from - 1] += conductance;
      if (to !== 0) matrix[from - 1][to - 1] -= conductance;
    }
  }
  // Normalize before pivoting. An absolute conductance cutoff would reject a
  // well-conditioned network when every resistance is uniformly large.
  for (let i = 0; i < n; i++) {
    const scale = matrix[i][i];
    if (!Number.isFinite(scale) || scale <= 0) return null;
    matrix[i] = matrix[i].map(value => value / scale);
  }
  for (let column = 0; column < n; column++) {
    let pivot = column;
    for (let row = column + 1; row < n; row++) {
      if (Math.abs(matrix[row][column]) > Math.abs(matrix[pivot][column])) pivot = row;
    }
    [matrix[column], matrix[pivot]] = [matrix[pivot], matrix[column]];
    const scale = matrix[column][column];
    if (!Number.isFinite(scale) || Math.abs(scale) <= Number.EPSILON * n) return null;
    matrix[column] = matrix[column].map(value => value / scale);
    for (let row = 0; row < n; row++) {
      if (row === column) continue;
      const factor = matrix[row][column];
      matrix[row] = matrix[row].map((value, i) => value - factor * matrix[column][i]);
    }
  }

  const drops = [0, ...matrix.map(row => row[n])];
  const volts = drops.map(drop => supply - drop);
  const balance = loads.slice();
  for (const [a, b, resistance] of edges) {
    const current = (drops[b] - drops[a]) / resistance;
    balance[a] += current;
    balance[b] -= current;
  }
  const residual = Math.max(0, ...balance.slice(1).map(Math.abs));
  if (![...volts, ...drops, residual].every(Number.isFinite)) return null;
  return { volts, drops, residual };
}
