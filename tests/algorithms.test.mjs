import test from 'node:test';
import assert from 'node:assert/strict';
import { allPairs, spatialBuckets, syntheticDies } from '../experiments/hybrid.mjs';
import { cornerTiles, spacingViolations, matchNetlists, routeGrid, compareCentroids, solvePowerNetwork } from '../experiments/models.mjs';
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
  const result = spacingViolations(edited, threshold, new Set(['B', 'D', 'F']), before.violations);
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
