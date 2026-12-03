"""Generate and independently check a synthetic two-layer, paired-rail layout."""

from dataclasses import dataclass
from itertools import product
from pathlib import Path
import json

import numpy as np
from scipy.optimize import linprog

from .circuit import Attachment, IP, Network

ROOT = Path(__file__).parent
LAYERS = ('M1', 'M2')
RAILS = ('VDD', 'VSS')


def load_fixture():
    data = json.loads((ROOT / 'fixtures.json').read_text())
    if data['schema_version'] != 1:
        raise ValueError('Unknown fixture schema')
    return data


class Workload:
    def __init__(self, spec):
        self.C = np.asarray(spec['C'], dtype=float)
        self.d = np.asarray(spec['d'], dtype=float)
        self.nominal = np.r_[1, spec['nominal']]
        vertices = []
        for i in range(len(self.d)):
            for j in range(i):
                rows = self.C[[i, j]]
                if abs(np.linalg.det(rows)) > 1e-12:
                    z = np.linalg.solve(rows, self.d[[i, j]])
                    if np.all(self.C @ z <= self.d + 1e-12):
                        vertices.append(tuple(z))
        self.vertices = np.asarray([(1., *v) for v in sorted(set(vertices))])
        if not len(vertices) or not np.all(self.C @ self.nominal[1:] <= self.d):
            raise ValueError('Invalid workload domain')

    def maximize_lp(self, coefficients):
        result = linprog(-coefficients[1:], A_ub=self.C, b_ub=self.d,
                         bounds=[(None, None)] * 2, method='highs')
        if not result.success:
            raise ValueError(f'Workload support LP failed: {result.message}')
        return float(coefficients[0] - result.fun), result.x


@dataclass(frozen=True)
class Edge:
    u: int
    v: int
    layer: str
    rail: str
    core: bool


@dataclass(frozen=True)
class Wire:
    rail: str
    layer: str
    box: tuple


@dataclass(frozen=True)
class Cut:
    rail: str
    box: tuple


def make_ip(spec, index, rng, load_factor, taps=2):
    count = spec['internal_nodes_per_rail']
    if count < 2:
        raise ValueError('Each IP rail needs at least two internal nodes')
    ports = 2*taps
    n = ports + 2*count
    lo, hi = ports, ports+count
    taps_at = np.rint(np.linspace(0,count-1,taps)).astype(int)
    ends = [(rail*taps+i, int(start+j)) for rail,start in enumerate((lo,hi)) for i,j in enumerate(taps_at)]
    base_taps = (spec['tap_R_ohm'] if taps == 2 else
                 [r for pair in np.asarray(spec['tap_R_ohm']).reshape(2,2)
                  for r in np.linspace(*pair,taps)])
    resistances = [float(r*rng.uniform(.86,1.14)) for r in base_taps]
    for begin, r in zip((lo, hi), spec['chain_R_ohm']):
        for k in range(begin, begin + count - 1):
            ends.append((k, k+1))
            resistances.append(float(r * rng.uniform(.85, 1.15)))
    loads = [(lo + count // 2, hi + count // 2), (hi-1, n-1)]
    J = np.zeros((n, 3))
    mode = np.asarray(spec['mode_A'], dtype=float) * np.asarray([1.2, .75] if index % 2 == 0 else [.72, 1.27])
    total = np.r_[spec['base_A'] * rng.uniform(.78, 1.25), mode] * load_factor
    for (p, m), fraction in zip(loads, spec['end_load_split']):
        J[p] -= total * fraction
        J[m] += total * fraction
    return IP(n, ports, tuple(ends), tuple(resistances), tuple(map(tuple, J)), tuple(loads),
              spec['load_budget_V'], spec['branch_capacity_A'])


class Mesh:
    """M1 segments are horizontal and M2 segments vertical. Different rails use offset tracks."""

    def __init__(self, spec, case, *, load_factor=1., via_factor=1.):
        self.spec = spec
        self.case = case
        tech = self.tech = spec['technology']
        self.size = case['size']
        self.widths = np.asarray([0.] + tech['widths_um'])
        self.cuts = np.asarray([0] + tech['cut_counts'])
        self.via_factor = via_factor
        rng = np.random.default_rng(case['seed'])
        self.blocked = frozenset(tuple(q) for q in case['blocked_cells'])
        self.nodes = [(rail, layer, x, y) for rail, layer, x, y in
                      product(RAILS, LAYERS, range(self.size), range(self.size)) if (x, y) not in self.blocked]
        self.index = {node: i for i, node in enumerate(self.nodes)}
        self.points = np.asarray([self.point(rail, x, y) for rail, _, x, y in self.nodes])
        self.edges = []
        for i, (rail, layer, x, y) in enumerate(self.nodes):
            dx, dy = (1, 0) if layer == 'M1' else (0, 1)
            neighbor = self.index.get((rail, layer, x + dx, y + dy))
            if neighbor is not None:
                # Reserve four legal boundary corridors that may be activated by the topology study.
                optional = (layer == 'M1' and y == 1 and x == self.size//2) or (
                    layer == 'M2' and x == self.size-2 and y == self.size//2)
                self.edges.append(Edge(i, neighbor, layer, rail, not optional))
            if layer == 'M1':
                self.edges.append(Edge(i, self.index[(rail, 'M2', x, y)], 'V12', rail, True))
        self.ends = tuple((edge.u, edge.v) for edge in self.edges)
        s = self.size-1
        corners = ((0,0),(s,s),(0,s),(s,0))
        self.sources = {(rail,'M1',x,y): spec['domains']['sources_V'][rail]
                        for rail in RAILS for x,y in case.get(rail.lower()+'_sources',corners)}
        taps = case.get('taps_per_rail',2)
        allowed = [(x,y) for x in range(1,s-taps+1) for y in range(1,s)
                   if all((column,y) not in self.blocked for column in range(x,x+taps))]
        positions = [allowed[i] for i in rng.choice(len(allowed),case['ip_count'],replace=False)]
        self.bindings = tuple(Attachment(f'IP{i}',tuple(self.index[(rail,'M1',col,y)]
                                                       for rail in RAILS for col in range(x,x+taps)),
                                         make_ip(spec['ip'],i,rng,load_factor,taps))
                              for i,(x,y) in enumerate(positions))
        self.network = Network(len(self.nodes), self.ends, {self.index[k]: v for k, v in self.sources.items()},
                               self.bindings)
        self.via = np.asarray([e.layer == 'V12' for e in self.edges])
        self.core = np.asarray([e.core for e in self.edges])
        pitch = tech['pitch_um']
        self.g_rate = np.asarray([1 / tech['via_R_ohm_per_cut'] if e.layer == 'V12'
                                  else 1 / (pitch * tech['layers'][e.layer]['sheet_ohm_per_square'])
                                  for e in self.edges])
        self.cap_rate = np.asarray([via_factor * tech['via_A_per_cut'] if e.layer == 'V12'
                                    else tech['layers'][e.layer]['capacity_A_per_um']
                                    for e in self.edges])
        self.weights = np.asarray([tech['via_cost_um2_per_cut'] if e.layer == 'V12'
                                   else tech['layers'][e.layer]['area_weight'] * (pitch+2*tech['end_extension_um'])
                                   for e in self.edges])
        index_by_ends = {pair: eid for eid, pair in enumerate(self.ends)}
        neighbors = [(i, index_by_ends[(v, w)]) for i, (u, v) in enumerate(self.ends) if not self.via[i]
                     for w in self.outgoing_collinear(u, v) if (v, w) in index_by_ends]
        self.pairs = np.asarray(neighbors, dtype=int).reshape(-1, 2)
        self.overlap_weights = np.asarray([2*tech['end_extension_um']*tech['layers'][self.edges[i].layer]['area_weight']
                                           for i,_ in neighbors])

    def point(self, rail, x, y):
        offset = self.tech['track_offset_um'] if rail == 'VSS' else 0
        pitch = self.tech['pitch_um']
        return x*pitch+offset, y*pitch+offset

    def outgoing_collinear(self, u, v):
        rail, layer, x, y = self.nodes[v]
        _, _, x0, y0 = self.nodes[u]
        neighbor = self.index.get((rail, layer, 2*x-x0, 2*y-y0))
        return () if neighbor is None else (neighbor,)

    def sizes(self, levels):
        levels = np.asarray(levels)
        if levels.shape != self.via.shape or np.any(levels < 0) or np.any(levels >= len(self.widths)):
            raise ValueError('Invalid catalog levels')
        return np.where(self.via, self.cuts[levels], self.widths[levels])

    def electrical(self, levels):
        sizes = self.sizes(levels)
        return sizes*self.g_rate, sizes*self.cap_rate

    def uniform(self, wire, via):
        return np.where(self.core, np.where(self.via, via, wire), 0).astype(int)

    def cost(self, levels):
        """Union area on collinear metal tracks plus via cost in equivalent square micrometres."""
        sizes = self.sizes(levels)
        left,right = self.pairs.T
        overlap = self.overlap_weights @ np.minimum(sizes[left],sizes[right])
        return float(self.weights @ sizes - overlap)

    def shapes(self, levels):
        wires, cuts = [], []
        ext = self.tech['end_extension_um']
        halfcut = self.tech['via_cut_width_um']/2
        for edge,size in zip(self.edges,self.sizes(levels)):
            if size == 0:
                continue
            x,y = self.points[edge.u]
            xx,yy = self.points[edge.v]
            if edge.layer == 'V12':
                for offset in (np.arange(int(size)) - (size-1)/2)*self.tech['via_cut_pitch_um']:
                    cuts.append(Cut(edge.rail, (x+offset-halfcut, y-halfcut, x+offset+halfcut, y+halfcut)))
            elif edge.layer == 'M1':
                wires.append(Wire(edge.rail, edge.layer, (x-ext,y-size/2,xx+ext,y+size/2)))
            else:
                wires.append(Wire(edge.rail, edge.layer, (x-size/2,y-ext,x+size/2,yy+ext)))
        return wires,cuts

    def verify_geometry(self, levels, shapes=None):
        """Extract graph from rectangles and via cuts under the declared lattice rules."""
        wires,cuts = self.shapes(levels) if shapes is None else shapes
        ext = self.tech['end_extension_um']
        pitch = self.tech['pitch_um']
        refs = {(rail, layer, tuple(p)): i for i, ((rail, layer, *_), p) in enumerate(zip(self.nodes, self.points))}
        extracted = {}
        landing = {}
        margin = 2.
        obstacles = [(x*pitch-margin,y*pitch-margin,x*pitch+self.tech['track_offset_um']+margin,
                      y*pitch+self.tech['track_offset_um']+margin) for x,y in self.blocked]
        widths = self.tech['widths_um']
        for wire in wires:
            x,y,xx,yy = wire.box
            if any(x < c and xx > a and y < d and yy > b for a,b,c,d in obstacles):
                raise ValueError('Drawn corridor intersects a blocked region')
            if wire.layer == 'M1':
                p, q, width = (x+ext,(y+yy)/2), (xx-ext,(y+yy)/2), yy-y
            elif wire.layer == 'M2':
                p, q, width = ((x+xx)/2,y+ext), ((x+xx)/2,yy-ext), xx-x
            else:
                raise ValueError('Unknown drawing layer')
            if not any(abs(width-old) < 1e-10 for old in widths) or abs(np.linalg.norm(np.subtract(q,p))-pitch) > 1e-10:
                raise ValueError('Illegal drawn corridor')
            key = tuple(refs.get((wire.rail,wire.layer,tuple(round(k,9) for k in point))) for point in (p,q))
            if None in key or key in extracted:
                raise ValueError('Blocked, off-grid or duplicate drawn corridor')
            extracted[key] = width
            for node in key:
                landing.setdefault(node,[]).append(wire.box)

        # The lattice and width catalog bound same-layer spacing even across domains.
        separation = min(self.tech['track_offset_um'],pitch-self.tech['track_offset_um']) - max(widths)
        if separation < self.tech['same_layer_spacing_um']:
            raise ValueError('Catalog violates same-layer spacing')
        via_groups = {}
        enclosure = self.tech['via_enclosure_um']
        half = self.tech['via_cut_width_um']/2
        for cut in cuts:
            x,y,xx,yy = cut.box
            offset = self.tech['track_offset_um'] if cut.rail == 'VSS' else 0
            center = ((x+xx)/2,(y+yy)/2)
            point = tuple(round((c-offset)/pitch)*pitch+offset for c in center)
            group = tuple(refs.get((cut.rail, layer, point)) for layer in LAYERS)
            if None in group or abs(xx-x-2*half) > 1e-10 or abs(yy-y-2*half) > 1e-10:
                raise ValueError('Invalid via cut')
            for node in group:
                if not any(a <= x-enclosure+1e-10 and b <= y-enclosure+1e-10 and
                           c >= xx+enclosure-1e-10 and d >= yy+enclosure-1e-10
                           for a,b,c,d in landing.get(node,())):
                    raise ValueError('Via lacks metal enclosure')
            via_groups.setdefault(group,[]).append((center[0]-point[0],center[1]-point[1]))
        for group, offsets in via_groups.items():
            n = len(offsets)
            expected_offsets = np.column_stack(((np.arange(n)-(n-1)/2)*self.tech['via_cut_pitch_um'], np.zeros(n)))
            if n not in self.tech['cut_counts'] or not np.allclose(sorted(offsets),expected_offsets,atol=1e-10):
                raise ValueError('Incorrect via cut array')
            extracted[group] = n
        expected = {key: value for key, value in zip(self.ends,self.sizes(levels)) if value}
        if extracted.keys() != expected.keys() or any(abs(extracted[k]-v)>1e-10 for k,v in expected.items()):
            raise ValueError('Drawn connectivity differs from electrical graph')

        neighbor = [[] for _ in self.nodes]
        for u,v in extracted:
            neighbor[u].append(v)
            neighbor[v].append(u)
        reached = set(self.network.fixed)
        queue = list(reached)
        for u in queue:
            for v in neighbor[u]:
                if self.nodes[u][0] != self.nodes[v][0]:
                    raise ValueError('Power and return are shorted')
                if v not in reached:
                    reached.add(v)
                    queue.append(v)
        if len(reached) != len(self.nodes):
            raise ValueError('Geometry has a component without a rail source')
        return {'wire_shapes': len(wires), 'via_cuts': len(cuts), 'reconstructed_edges': len(extracted)}
