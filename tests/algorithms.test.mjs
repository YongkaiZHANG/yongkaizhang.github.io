import test from 'node:test';
import assert from 'node:assert/strict';
import { allPairs, spatialBuckets, syntheticDies, benchmark } from '../experiments/hybrid.mjs';
import { cornerTiles, spacingViolations, updateSpacing, matchNetlists, routeGrid, compareCentroids, solvePowerNetwork } from '../experiments/models.mjs';
import { routingFixture, spacingFixture, referenceNetlist, sampleNetlist, centroidPatterns } from '../experiments/fixtures.mjs';

test('hybrid buckets agree with the reference across sizes, densities, and tolerances', () => {
  for (const [side, pitch] of [[4, 24], [20, 4], [40, 24], [60, 24]]) {
    for (const tolerance of [0, 4, 12]) {
      const fixture = [...syntheticDies(side, pitch), tolerance];
      const reference = allPairs(...fixture);
      const indexed = spatialBuckets(...fixture);
      assert.deepEqual(indexed.matches.sort((a, b) => a - b), reference.matches);
      assert.equal(reference.checks, side ** 4);
      assert.ok(indexed.checks <= reference.checks);
    }
  }
});

test('hybrid search keeps duplicates and includes points on signed cell boundaries', () => {
  const a = [{ x: -4, y: 0 }, { x: 0, y: 0 }];
  const b = [{ x: -4, y: 0 }, { x: -4, y: 0 }, { x: -3, y: 0 }, { x: 0, y: 4 }];
  for (const algorithm of [allPairs, spatialBuckets]) {
    assert.deepEqual(algorithm(a, b, 0).matches, [0, 1]);
    assert.deepEqual(algorithm(a, b, 4).matches.sort((x, y) => x - y), [0, 1, 2, 4, 5, 6, 7]);
    assert.deepEqual(algorithm([], b, 4).matches, []);
  }
});

test('corner tiles cover solid and empty cells exactly once and stitches cross the expected corner', () => {
  const grid = [[0, 1, 1, 0, 0], [1, 1, 0, 0, 0], [0, 0, 0, 0, 1], [0, 0, 0, 0, 1]];
  const { tiles } = cornerTiles(grid);
  const owners = (x, y) => tiles.filter(tile => tile.x <= x && tile.right > x && tile.y <= y && tile.bottom > y);
  for (const [y, row] of grid.entries()) {
    for (const [x, solid] of row.entries()) {
      const hits = owners(x, y);
      assert.equal(hits.length, 1);
      assert.equal(hits[0].solid, Boolean(solid));
    }
  }
  for (const tile of tiles) {
    for (const [direction, point] of Object.entries({
      north: [tile.right - 1, tile.y - 1], east: [tile.right, tile.y],
      south: [tile.x, tile.bottom], west: [tile.x - 1, tile.bottom - 1]
    })) assert.equal(tile.stitches[direction], owners(...point)[0]?.id ?? null);
  }
  assert.equal(tiles.find(tile => tile.x === 4 && tile.y === 2).bottom, 4);
});

test('incremental spacing equals a fresh scan for movement, insertion, and removal', () => {
  const threshold = 2;
  const before = spacingViolations(spacingFixture, threshold);
  assert.deepEqual(before.violations, [['A', 'B'], ['B', 'D']]);
  const edited = spacingFixture.filter(shape => shape.id !== 'D').map(shape => shape.id === 'B'
    ? { ...shape, x: 6, right: 8 } : shape);
  edited.push({ id: 'F', x: 5, right: 6, y: 5, bottom: 6 });
  const result = updateSpacing(edited, threshold, before);
  assert.deepEqual(result.violations, spacingViolations(edited, threshold).violations);
  assert.deepEqual(result.violations, [['B', 'C'], ['B', 'E'], ['B', 'F']]);
  assert.ok(result.checks < spacingViolations(edited, threshold).checks);
  assert.equal(spacingViolations([{ id: 'A', x: 0, right: 1, y: 0, bottom: 1 },
    { id: 'B', x: 3, right: 4, y: 0, bottom: 1 }], 2).violations.length, 0);
});

test('LVS checks fixed ports, typed devices, and missing or merged internal nets', () => {
  assert.equal(matchNetlists(referenceNetlist, sampleNetlist('match')), true);
  assert.equal(matchNetlists(referenceNetlist, sampleNetlist('open')), false);
  assert.equal(matchNetlists(referenceNetlist, sampleNetlist('short')), false);
  const wrongType = sampleNetlist('match');
  wrongType.devices[0].type = 'R';
  assert.equal(matchNetlists(referenceNetlist, wrongType), false);
  assert.equal(matchNetlists(referenceNetlist, { ...sampleNetlist('match'), ports: { IN: 'in', OUT: 'out', BAD: 'ground' } }), false);
});

// An independent relaxation oracle without a priority queue or a heuristic.
function referenceRoute({ width, height, blocked, start, end, clearance, bend }) {
  const key = ([x, y], direction) => [x, y, direction].join('/');
  const allowed = ([x, y]) => x >= 0 && y >= 0 && x < width && y < height &&
    !blocked.some(([bx, by]) => Math.abs(bx - x) + Math.abs(by - y) <= clearance);
  if (!allowed(start) || !allowed(end)) return null;
  if (start.join() === end.join()) return 0;
  let costs = new Map([[key(start, 'start'), 0]]);
  const directions = [[0, 1], [-1, 0], [0, -1], [1, 0]];
  for (let iteration = 0; iteration < width * height * 4; iteration++) {
    const next = new Map(costs);
    let modified = false;
    for (const [state, cost] of costs) {
      const [x, y, from] = state.split('/');
      for (const [dx, dy] of directions) {
        const direction = [dx, dy].join(',');
        const target = [Number(x) + dx, Number(y) + dy];
        if (!allowed(target)) continue;
        const to = key(target, direction);
        const estimate = cost + 1 + (from === 'start' || from === direction ? 0 : bend);
        if (estimate < (next.get(to) ?? Infinity)) {
          next.set(to, estimate);
          modified = true;
        }
      }
    }
    costs = next;
    if (!modified) break;
  }
  const found = Math.min(...directions.map(dir => costs.get(key(end, dir.join(','))) ?? Infinity));
  return Number.isFinite(found) ? found : null;
}

test('A* route cost agrees with a direction-aware relaxation oracle', () => {
  for (const clearance of [0, 1, 2]) {
    for (const bend of [0, 2, 8]) {
      const fixture = { ...routingFixture, clearance, bend };
      const result = routeGrid(fixture);
      assert.equal(result.cost, referenceRoute(fixture));
      if (result.cost === null) assert.equal(result.route.length, 0);
      else {
        assert.deepEqual(result.route[0], fixture.start);
        assert.deepEqual(result.route.at(-1), fixture.end);
        let lastDirection;
        let cost = 0;
        for (const [i, [x, y]] of result.route.entries()) {
          assert.ok(x >= 0 && x < fixture.width && y >= 0 && y < fixture.height);
          assert.ok(fixture.blocked.every(([bx, by]) => Math.abs(x - bx) + Math.abs(y - by) > clearance));
          if (i === 0) continue;
          const previous = result.route[i - 1];
          const dx = x - previous[0];
          const dy = y - previous[1];
          assert.equal(Math.abs(dx) + Math.abs(dy), 1);
          const direction = [dx, dy].join(',');
          cost += 1 + (lastDirection && direction !== lastDirection ? bend : 0);
          lastDirection = direction;
        }
        assert.equal(result.cost, cost);

      }
    }
  }
  const single = { ...routingFixture, start: [0, 0], end: [0, 0], clearance: 0, bend: 2 };
  assert.equal(routeGrid(single).cost, 0);
  assert.equal(routeGrid({ ...single, blocked: [[0, 0]] }).cost, null);
});

test('centroid fields match analytical linear and quadratic values', () => {
  assert.equal(compareCentroids(centroidPatterns.common, 3, 0).mismatch, 0);
  assert.equal(compareCentroids(centroidPatterns.common, 0, 1).mismatch, 2);
  assert.equal(compareCentroids(centroidPatterns.grouped, 3, 0).mismatch, -6);
  assert.deepEqual(compareCentroids(centroidPatterns.split, 3, 0).a, [0, 0]);
});

test('IR solver matches a series chain, detects disconnection, and conserves current in a mesh', () => {
  const edges = [[0, 1, 2], [1, 2, 3]];
  const result = solvePowerNetwork(3, edges, [0, 0, 0.02], 1);
  assert.ok(Math.abs(result.volts[1] - .96) < 1e-10);
  assert.ok(Math.abs(result.volts[2] - .90) < 1e-10);
  assert.ok(result.residual < 1e-10);
  assert.ok(solvePowerNetwork(3, edges, [0, 0, 0], 1).volts.every(v => Math.abs(v - 1) < 1e-10));
  assert.equal(solvePowerNetwork(3, [[0, 1, 2]], [0, 0, 0.02], 1), null);
  const mesh = solvePowerNetwork(3, [...edges, [0, 2, 5]], [0, 0, .02], 1);
  assert.ok(Math.abs(mesh.volts[2] - .95) < 1e-10);
  assert.ok(mesh.residual < 1e-10);
});


test('hybrid distributions expose sparse, clustered, duplicate, and coincident candidate costs', () => {
  for (const distribution of ['uniform', 'clusters', 'duplicates', 'coincident']) {
    const [a, b] = syntheticDies(8, 24, distribution);
    for (const tolerance of [0, 4, 12]) {
      const expected = allPairs(a, b, tolerance);
      const actual = spatialBuckets(a, b, tolerance);
      assert.deepEqual(actual.matches.sort((x, y) => x - y), expected.matches);
      if (distribution === 'coincident') assert.equal(actual.checks, a.length * b.length);
    }
  }
  assert.equal(spatialBuckets([{ x: -0.5, y: 1 }], [], 0).checks, 0);
  assert.deepEqual(spatialBuckets([{ x: -0.5, y: 1 }], [{ x: 0.25, y: 1 }], .75).matches, [0]);
  const result = benchmark({ distribution: 'coincident', side: 20, pitch: 24, tolerance: 0 });
  assert.equal(result.agrees, true);
  assert.equal(result.matchCount, 160000);
  assert.equal(result.methods.spatialBuckets.checks, result.methods.allPairs.checks);
  for (const method of Object.values(result.methods)) {
    assert.equal(method.samples.length, 5);
    assert.ok(method.samples.every(({ indexMs, queryMs, totalMs }) => indexMs >= 0 && queryMs >= 0 && totalMs >= 0));
  }
  assert.throws(() => benchmark({ side: 60, pitch: 24, tolerance: 4, distribution: 'coincident' }), RangeError);
});

test('incremental DRC invalidates rule changes and distinguishes touching from overlap', () => {
  const shape = (id, x, right, y = 0, bottom = 2) => ({ id, x, right, y, bottom });
  const a = shape('A', 0, 2);
  const touch = shape('B', 2, 4);
  const overlap = shape('B', 1, 3);
  assert.deepEqual(spacingViolations([a, touch], 0).violations, []);
  assert.deepEqual(spacingViolations([a, overlap], 0).violations, [['A', 'B']]);
  assert.deepEqual(spacingViolations([a, shape('C', 2, 3, 2, 4)], 1).violations, [['A', 'C']]);
  const previous = spacingViolations([a, touch, shape('C', 6, 8)], 0);
  const change = updateSpacing([a, touch, shape('C', 6, 8)], 1, previous);
  assert.equal(change.checks, 3);
  assert.deepEqual(change.violations, [['A', 'B']]);
  const moved = updateSpacing([a, touch, shape('C', 9, 10)], 1, change);
  assert.equal(moved.checks, 2);
  assert.deepEqual(moved.violations, [['A', 'B']]);
  assert.deepEqual(updateSpacing([a, shape('C', 9, 10)], 1, moved).violations, []);
});

test('LVS handles symmetry and rejects changes in terminal order and device cardinality', () => {
  const one = { ports: { A: 'a', B: 'b' }, devices: [{ type: 'X', nets: ['a', 'b'] }] };
  const reverse = { ports: one.ports, devices: [{ type: 'X', nets: ['b', 'a'] }] };
  assert.equal(matchNetlists(one, reverse), false);
  assert.equal(matchNetlists(one, { ...one, devices: [] }), false);
  assert.equal(matchNetlists(one, { ...one, devices: [...one.devices, ...one.devices] }), false);
  const network = { ports: { A: 'a', B: 'b' }, devices: [
    { type: 'X', nets: ['a', 'w'] }, { type: 'X', nets: ['a', 'z'] },
    { type: 'X', nets: ['w', 'b'] }, { type: 'X', nets: ['z', 'b'] }
  ] };
  assert.equal(matchNetlists(network, { ...network, devices: [...network.devices].reverse() }), true);
});

test('weighted centroids respond to both spatial gradient axes', () => {
  const symmetric = compareCentroids(['AB', 'BA'], [2, 4], 0);
  assert.equal(symmetric.mismatch, 0);
  const weighted = compareCentroids(['AB', 'BA'], [2, 4], 0, [[2, 1], [1, 1]]);
  assert.ok(Math.abs(weighted.a[0] + 1 / 6) < 1e-12);
  assert.ok(Math.abs(weighted.a[1] + 1 / 6) < 1e-12);
  assert.equal(weighted.mismatch, -1);
  assert.throws(() => compareCentroids(['AB'], 0, 0, [[0, 1]]), RangeError);
});

test('IR retains small drops and a uniformly scaled network is still solvable', () => {
  const small = solvePowerNetwork(2, [[0, 1, 1]], [0, 1e-16], 1);
  assert.equal(small.drops[1], 1e-16);
  assert.equal(small.residual, 0);
  const large = solvePowerNetwork(3, [[0, 1, 1e15], [1, 2, 1e15]], [0, 0, 1e-16], 1);
  assert.ok(Math.abs(large.volts[2] - .8) < 1e-12);
  assert.equal(solvePowerNetwork(3, [[1, 2, 1e15]], [0, 0, 1e-16], 1), null);
  assert.throws(() => solvePowerNetwork(2, [[0, 1, 0]], [0, 0], 1), RangeError);
});

test('hybrid search methods reject the same invalid domains and preserve very small distances', () => {
  const point = [{ x: 0, y: 0 }];
  for (const search of [allPairs, spatialBuckets]) {
    for (const tolerance of [-1, NaN, Infinity, '4', Number.MAX_VALUE]) {
      assert.throws(() => search(point, point, tolerance), RangeError);
    }
    for (const invalid of [NaN, Infinity, Number.MAX_VALUE, '0', undefined]) {
      assert.throws(() => search([{ x: invalid, y: 0 }], point, 0), RangeError);
      assert.throws(() => search(point, [{ x: 0, y: invalid }], 0), RangeError);
    }
    assert.throws(() => search({}, point, 0), TypeError);
    assert.deepEqual(search(point, [{ x: 1e-200, y: 0 }], 0).matches, []);
    assert.deepEqual(search(point, [{ x: 1e-200, y: 0 }], 1e-200).matches, [0]);
    assert.deepEqual(search(point, [{ x: 2e-200, y: 0 }], 1e-200).matches, []);
  }
});

test('educational models reject invalid shape, routing, device, and network inputs', () => {
  assert.throws(() => cornerTiles([[1], [1, 0]]), RangeError);
  assert.throws(() => cornerTiles([[2]]), RangeError);
  for (const invalid of [{ right: NaN }, { bottom: 1 }, { id: 2 }]) {
    assert.throws(() => spacingViolations([{ ...spacingFixture[0], ...invalid }], 1), RangeError);
  }
  assert.throws(() => matchNetlists(referenceNetlist, { ...referenceNetlist, devices: [{ type: 'X', nets: [null] }] }), RangeError);
  const route = { ...routingFixture, bend: 1, clearance: 0 };
  for (const invalid of [{ bend: -1 }, { clearance: NaN }, { start: [1.5, 0] }, { blocked: [[999, 0]] }]) {
    assert.throws(() => routeGrid({ ...route, ...invalid }), RangeError);
  }
  assert.equal(routeGrid({ ...route, start: [-1, 0] }).cost, null);
  for (const args of [[['AA'], 1, 0], [['AC'], 1, 0], [['AB'], [1], 0], [['AB'], 1, 0, [[null]]]]) {
    assert.throws(() => compareCentroids(...args), RangeError);
  }
  for (const args of [
    [2, [[0, 3, 1]], [0, 1], 1], [2, [[0, 0, 1]], [0, 1], 1],
    [2, [[0, 1, 1]], [0, NaN], 1], [2, [[0, 1, 1]], [0], 1], [2, [[0, 1, 1]], [0, 1], Infinity]
  ]) assert.throws(() => solvePowerNetwork(...args), RangeError);
});

test('hybrid distance decisions match independently derived axis and 3–4–5 geometry', () => {
  const cases = [
    { center: [-4, -3], points: [[-1, 1], [-1, 0.75], [-1, 1.25]], tolerance: 5, expected: [0, 1] },
    { center: [-0.75, 0.5], points: [[-0.375, 1], [-0.375, 0.875], [-0.375, 1.125]], tolerance: 0.625, expected: [0, 1] },
    { center: [-0.5, 0.25], points: [[-0.5, 0.25], [-0.5, 0.25 + 2 ** -52]], tolerance: 0, expected: [0] },
    { center: [0, 0], points: [[2 ** -540, 0], [-(2 ** -539), 0]], tolerance: 2 ** -540, expected: [0] }
  ];
  const pad = ([x, y]) => ({ x, y });
  for (const search of [allPairs, spatialBuckets]) {
    for (const { center, points, tolerance, expected } of cases) {
      assert.deepEqual(search([pad(center)], points.map(pad), tolerance).matches.sort((a, b) => a - b), expected);
    }
    const limit = Number.MAX_SAFE_INTEGER / 4;
    assert.deepEqual(search([pad([limit, -limit])], [pad([limit, -limit])], 0).matches, [0]);
    assert.throws(() => search([pad([limit + 1, 0])], [], 0), RangeError);
  }
});
