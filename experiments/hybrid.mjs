function withinTolerance(a, b, limitSquared) {
  const x = a.x - b.x;
  const y = a.y - b.y;
  return x * x + y * y <= limitSquared;
}

export function allPairs(dieA, dieB, tolerance) {
  const matches = [];
  const limitSquared = tolerance * tolerance;
  for (let i = 0; i < dieA.length; i++) {
    for (let j = 0; j < dieB.length; j++) {
      if (withinTolerance(dieA[i], dieB[j], limitSquared)) matches.push(i * dieB.length + j);
    }
  }
  return { matches, checks: dieA.length * dieB.length };
}

export function spatialBuckets(dieA, dieB, tolerance, countChecks = true) {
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
        if (countChecks) checks += bucket.length;
        for (const j of bucket) {
          if (withinTolerance(a, dieB[j], limitSquared)) matches.push(i * dieB.length + j);
        }
      }
    }
  }
  return { matches, checks };
}

export function syntheticDies(side, pitch = 24) {
  const dieA = Array.from({ length: side * side }, (_, i) => ({
    x: (i % side) * pitch,
    y: Math.floor(i / side) * pitch
  }));
  const dieB = dieA.map(({ x, y }, i) => ({
    x: x + (i % 7) - 3,
    y: y + ((Math.floor(i / 7) + i) % 7) - 3
  }));
  return [dieA, dieB];
}

export function benchmark(side, pitch = 24, tolerance = 4) {
  const args = [...syntheticDies(side, pitch), tolerance];
  const methods = [allPairs, spatialBuckets];
  const measures = methods.map(method => ({ result: method(...args), times: [] }));
  for (let sample = 0; sample < 5; sample++) {
    for (const [i, method] of methods.entries()) {
      const start = performance.now();
      const timed = method(...args, false);
      measures[i].times.push(performance.now() - start);
      if (timed.matches.length !== measures[i].result.matches.length) {
        throw new Error('Benchmark changed between repetitions');
      }
    }
  }

  const expected = measures[0].result.matches;
  const actual = measures[1].result.matches.sort((a, b) => a - b);
  const agrees = expected.length === actual.length && expected.every((pair, i) => pair === actual[i]);
  return { measures, agrees, matchCount: expected.length };
}
