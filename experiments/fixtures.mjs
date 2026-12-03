export const routingFixture = {
  width: 12, height: 8, start: [1, 3], end: [10, 4],
  blocked: [[4, 1], [4, 2], [4, 3], [4, 4], [4, 5], [7, 3], [7, 4], [7, 5], [7, 6]]
};

export const spacingFixture = [
  { id: 'A', x: 1, y: 1, right: 3, bottom: 3 },
  { id: 'B', x: 4, y: 2, right: 6, bottom: 4 },
  { id: 'C', x: 8, y: 1, right: 10, bottom: 3 },
  { id: 'D', x: 3, y: 5, right: 5, bottom: 7 },
  { id: 'E', x: 9, y: 5, right: 11, bottom: 7 }
];

export const referenceNetlist = {
  ports: { IN: 'a', OUT: 'c', GND: 'g' },
  devices: [{ type: 'R', nets: ['a', 'b'] }, { type: 'R', nets: ['b', 'c'] }, { type: 'C', nets: ['c', 'g'] }]
};

export function sampleNetlist(kind) {
  const ports = { IN: 'in', OUT: 'out', GND: 'ground' };
  const middle = kind === 'short' ? 'out' : 'node';
  return { ports, devices: [{ type: 'C', nets: ['out', 'ground'] },
    { type: 'R', nets: [kind === 'open' ? 'floating' : middle, 'out'] },
    { type: 'R', nets: ['in', middle] }] };
}

export const centroidPatterns = {
  common: ['ABBA'],
  grouped: ['AABB'],
  split: ['AB', 'BA']
};
