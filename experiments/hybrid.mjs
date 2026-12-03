export const hybridModelVersion = 2;

const coordinateLimit = Number.MAX_SAFE_INTEGER / 4;

function checkPadInputs(dieA, dieB, tolerance) {
  if (!Number.isFinite(tolerance) || tolerance < 0 || tolerance > coordinateLimit) {
    throw new RangeError('Center tolerance must be nonnegative and within the coordinate range');
  }
  for (const die of [dieA, dieB]) {
    if (!Array.isArray(die)) throw new TypeError('Pad sets must be arrays');
    for (const pad of die) {
      if (![pad?.x, pad?.y].every(value => Number.isFinite(value) && Math.abs(value) <= coordinateLimit)) {
        throw new RangeError('Pad coordinates must be finite and within the supported range');
      }
    }
  }
  if (!Number.isSafeInteger(dieA.length * dieB.length)) throw new RangeError('Pair identifiers exceed the safe integer range');
}

function withinTolerance(a, b, limitSquared, tolerance) {
  const x = a.x - b.x;
  const y = a.y - b.y;
  // Exact matching and subnormal squared distances must not collapse to the same value.
  if (tolerance === 0) return x === 0 && y === 0;
  return limitSquared >= 2 ** -1022 ? x * x + y * y <= limitSquared : Math.hypot(x, y) <= tolerance;
}

export function allPairs(dieA, dieB, tolerance) {
  checkPadInputs(dieA, dieB, tolerance);
  return scanAllPairs(dieA, dieB, tolerance);
}

function scanAllPairs(dieA, dieB, tolerance) {
  const matches = [];
  const limitSquared = tolerance * tolerance;
  for (let i = 0; i < dieA.length; i++) {
    for (let j = 0; j < dieB.length; j++) {
      if (withinTolerance(dieA[i], dieB[j], limitSquared, tolerance)) matches.push(i * dieB.length + j);
    }
  }
  return { matches, checks: dieA.length * dieB.length };
}

const cellAt = (value, size) => Math.floor(value / size);
const cellKey = (x, y) => x + ',' + y;

function makePadIndex(dieB, tolerance) {
  const cellSize = Math.max(tolerance, 1);
  const buckets = new Map();
  for (let j = 0; j < dieB.length; j++) {
    const { x, y } = dieB[j];
    const key = cellKey(cellAt(x, cellSize), cellAt(y, cellSize));
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(j);
  }
  return { dieB, tolerance, cellSize, buckets };
}

function queryPadIndex(dieA, index, countChecks = true) {
  const { dieB, tolerance, cellSize, buckets } = index;
  const limitSquared = tolerance * tolerance;
  const matches = [];
  let checks = 0;
  for (let i = 0; i < dieA.length; i++) {
    const a = dieA[i];
    const bottom = cellAt(a.y - tolerance, cellSize);
    const top = cellAt(a.y + tolerance, cellSize);
    const left = cellAt(a.x - tolerance, cellSize);
    const right = cellAt(a.x + tolerance, cellSize);
    for (let y = bottom; y <= top; y++) {
      for (let x = left; x <= right; x++) {
        const bucket = buckets.get(cellKey(x, y));
        if (!bucket) continue;
        if (countChecks) checks += bucket.length;
        for (const j of bucket) {
          if (withinTolerance(a, dieB[j], limitSquared, tolerance)) matches.push(i * dieB.length + j);
        }
      }
    }
  }
  return { matches, checks };
}

export function spatialBuckets(dieA, dieB, tolerance) {
  checkPadInputs(dieA, dieB, tolerance);
  return queryPadIndex(dieA, makePadIndex(dieB, tolerance));
}

export function syntheticDies(side, pitch = 24, distribution = 'uniform') {
  if (!['uniform', 'clusters', 'duplicates', 'coincident'].includes(distribution) ||
      !Number.isInteger(side) || side < 1 || side > 60 || !Number.isFinite(pitch) || pitch <= 0 || pitch > 96) {
    throw new RangeError('Invalid synthetic fixture configuration');
  }
  const dieA = Array.from({ length: side * side }, (_, i) => {
    switch (distribution) {
      case 'uniform': return { x: (i % side) * pitch, y: Math.floor(i / side) * pitch };
      case 'clusters': {
        // Fixed small groups, with well-separated centers and signed coordinates.
        const group = Math.floor(i / 16);
        return { x: (group % side - Math.floor(side / 2)) * pitch * 3 + i % 4,
          y: Math.floor(group / side) * pitch * 3 + Math.floor(i % 16 / 4) };
      }
      case 'duplicates': {
        const site = Math.floor(i / 4);
        return { x: (site % side) * pitch, y: Math.floor(site / side) * pitch };
      }
      case 'coincident': return { x: 0, y: 0 };
      default: throw new RangeError('Unknown distribution');
    }
  });
  const preserve = distribution === 'duplicates' || distribution === 'coincident';
  const dieB = dieA.map(({ x, y }, i) => preserve ? { x, y } : {
    x: x + (i % 7) - 3,
    y: y + ((Math.floor(i / 7) + i) % 7) - 3
  });
  return [dieA, dieB];
}

export function benchmark({ side, pitch, tolerance, distribution }) {
  if (![20, 40, 60].includes(side) || ![4, 24, 96].includes(pitch) || ![0, 4, 12].includes(tolerance) ||
      (distribution === 'coincident' && side > 20)) throw new RangeError('Benchmark configuration exceeds the supported fixture bounds');
  const [dieA, dieB] = syntheticDies(side, pitch, distribution);
  // Untimed warm-up and complete candidate enumeration for correctness.
  const baseline = allPairs(dieA, dieB, tolerance);
  const indexed = spatialBuckets(dieA, dieB, tolerance);
  const agrees = baseline.matches.length === indexed.matches.length &&
    indexed.matches.sort((a, b) => a - b).every((pair, i) => pair === baseline.matches[i]);

  function scanReference() {
    const start = performance.now();
    const result = scanAllPairs(dieA, dieB, tolerance);
    const end = performance.now();
    if (result.matches.length !== baseline.matches.length) throw new Error('Reference output changed');
    return { indexMs: 0, queryMs: end - start, totalMs: end - start };
  }
  function scanIndexed() {
    const start = performance.now();
    const index = makePadIndex(dieB, tolerance);
    const built = performance.now();
    const result = queryPadIndex(dieA, index, false);
    const end = performance.now();
    if (result.matches.length !== indexed.matches.length) throw new Error('Indexed output changed');
    return { indexMs: built - start, queryMs: end - built, totalMs: end - start };
  }

  const allPairsSamples = [];
  const indexedSamples = [];
  for (let trial = 0; trial < 5; trial++) {
    if (trial % 2 === 0) {
      allPairsSamples.push(scanReference());
      indexedSamples.push(scanIndexed());
    } else {
      indexedSamples.push(scanIndexed());
      allPairsSamples.push(scanReference());
    }
  }
  return {
    version: hybridModelVersion,
    agrees,
    matchCount: baseline.matches.length,
    methods: {
      allPairs: { checks: baseline.checks, samples: allPairsSamples },
      spatialBuckets: { checks: indexed.checks, samples: indexedSamples }
    }
  };
}
