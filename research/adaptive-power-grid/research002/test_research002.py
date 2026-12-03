"""Research-specific tests, run with the pinned scientific dependencies."""

from dataclasses import replace
from fractions import Fraction
from itertools import pairwise
import hashlib
import json
from pathlib import Path
import unittest

import numpy as np

from .certify import certified_bound, certified_decision, compress
from .circuit import Contract, IP, Network, assemble_ports, compile_ip
from .mesh import Mesh, Workload, load_fixture
from .reference import check_derivatives
from .search import evaluate, optimize, uniform_sweep
from .run import difference, lp_checks


def union_area(rectangles):
    """Sweep vertical slabs independently of the model's collinear overlap formula."""
    total = 0.
    columns = sorted({x for a,_,c,_ in rectangles for x in (a,c)})
    for start,end in pairwise(columns):
        intervals = sorted((b,d) for a,b,c,d in rectangles if a<end and c>start)
        if not intervals:
            continue
        low,high = intervals[0]
        covered = 0.
        for b,d in intervals[1:]:
            if b > high:
                covered += high-low
                low,high = b,d
            else:
                high = max(high,d)
        total += (end-start)*(covered+high-low)
    return total


class PowerGridTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = load_fixture()
        cls.workload = Workload(cls.spec['workload'])
        cls.mesh = Mesh(cls.spec,cls.spec['cases'][0])
        cls.baseline,_ = uniform_sweep(cls.mesh,cls.workload.vertices)

    def test_exact_paired_fixture_with_port_stamps(self):
        # z1 sets the balanced transfer between the two known terminal nodes. The
        # independent inter-rail load is 1/10 + z2/50 A. Internal R+=1/5, R-=3/10.
        ip = IP(4,2,((0,2),(3,1)),(.2,.3),
                ((0.,-.03,0.),(0.,.03,0.),(-.1,0.,-.02),(.1,0.,.02)),
                ((2,3),),.8,.15)
        c = compile_ip(ip)
        np.testing.assert_allclose(c.S,0,atol=1e-14)
        top = Network(2,[],{0:1.,1:0.},[])
        state = top.solve(np.asarray([]),assemble_ports(2,[((0,1),c)]))
        mode = np.array([1.,.25,.75])
        demand = Fraction(1,10)+Fraction(3,4)*Fraction(1,50)
        port_load = demand+Fraction(1,4)*Fraction(3,100)
        effective = 1-demand*(Fraction(1,5)+Fraction(3,10))
        self.assertAlmostEqual((state.ip_voltage[0][2]-state.ip_voltage[0][3]) @ mode,float(effective))
        np.testing.assert_allclose(c.eta @ mode,[float(port_load),-float(port_load)],atol=1e-14)
        np.testing.assert_allclose(state.ip_current[0] @ mode,[float(demand)]*2,atol=1e-14)
        with self.assertRaisesRegex(ValueError,'floating'):
            compile_ip(replace(ip,ends=((0,2),),resistances=(.2,)))

    def test_export_reuse_and_invalidation(self):
        nw = self.mesh.network
        compiled = nw.compile()
        top = Network(nw.nodes,nw.ends,nw.fixed,[])
        parsed = [Contract.from_export(json.loads(json.dumps(c.export())),c.fingerprint) for c in compiled]
        assembled = assemble_ports(top.nodes,zip((a.terminals for a in self.mesh.bindings),parsed))
        for wire,via in ((1,1),(3,2),(2,3)):
            g,_ = self.mesh.electrical(self.mesh.uniform(wire,via))
            a,b = difference(nw.solve(g),top.solve(g,assembled))
            self.assertLess(a,1e-10)
            self.assertLess(b,1e-10)
        with self.assertRaisesRegex(ValueError,'fingerprint'):
            Contract.from_export(compiled[0].export(),'foreign IP')
        raw = compiled[0].export()
        raw['S'][0][0] = float('nan')
        with self.assertRaisesRegex(ValueError,'coefficients'):
            Contract.from_export(raw,compiled[0].fingerprint)

    def test_uncertainty_and_certificate(self):
        example = self.mesh.bindings[0]
        c = compile_ip(example.ip)
        p = compress(example.ip,c,self.workload)
        self.assertEqual(p['status'],'verified')
        self.assertGreater(len(p['certificates']),0)
        A,b,F,h,box = [np.asarray(p[k]) for k in ('A','b','safety_rows','safety_limits','domain_box')]
        for row in p['certificates']:
            i = row['omitted_index']
            bound = certified_bound(A,b,F[i],row['dual'],box)
            self.assertEqual(bound,Fraction(row['upper_bound_exact']))
            self.assertLess(bound,Fraction(float(h[i])))
            self.assertNotIn(i,p['kept'])
        v = self.baseline.solved.voltage[list(example.terminals)].copy()
        self.assertEqual(certified_decision(p,v,self.workload),True)
        wider = Workload({**self.spec['workload'],'d':[0,0,1,1,2.]})
        self.assertIsNone(certified_decision(p,v,wider))
        v[0,0] += .2
        self.assertIsNone(certified_decision(p,v,self.workload))
        self.assertEqual(set(map(tuple,self.workload.vertices[:,1:])),
                         {(0.,0.),(1.,0.),(0.,1.),(1.,.25),(.25,1.)})
        self.assertLess(lp_checks(self.baseline,self.workload)['maximum_normalized_error'],1e-9)

    def test_geometry_and_termination(self):
        mesh = self.mesh
        base = self.baseline
        wires,cuts = mesh.shapes(base.levels)
        expected = sum(union_area([w.box for w in wires if w.layer == name])*props['area_weight']
                       for name,props in mesh.tech['layers'].items())
        expected += len(cuts)*mesh.tech['via_cost_um2_per_cut']
        self.assertAlmostEqual(expected,base.cost,places=7)
        with self.assertRaisesRegex(ValueError,'via cut array'):
            mesh.verify_geometry(base.levels,(wires,cuts[:-1]))
        levels = base.levels.copy()
        ports = {p for binding in mesh.bindings for p in binding.terminals}
        goal = next(i for i in mesh.network.top_free if i not in ports)
        for k,edge in enumerate(mesh.edges):
            if goal in (edge.u,edge.v):
                levels[k] = 0
        with self.assertRaisesRegex(ValueError,'component'):
            evaluate(mesh,levels,self.workload.vertices)
        found,trace = optimize(base,self.workload.vertices,'adjoint',16,8,topology=True)
        self.assertLessEqual(trace['trials'],16)
        self.assertTrue(found.feasible)
        self.assertGreater(trace['topology_edits'],0)
        self.assertLess(found.cost,base.cost)
        self.assertEqual(mesh.verify_geometry(found.levels),found.geometry)

    def test_adjoint_at_multiple_operating_points(self):
        mesh,domain = self.mesh,self.workload
        for levels in (self.baseline.levels,mesh.uniform(2,2)):
            checked = check_derivatives(mesh,levels,[domain.nominal,*domain.vertices[:2]])
            self.assertEqual(checked['points'],9)
            for key,err in checked['max_absolute_derivative_error'].items():
                self.assertLess(err,1e-7,key)

    def test_saved_results_fingerprints_and_thresholds(self):
        root = Path(__file__).parent
        results = json.loads((root/'results.json').read_text())
        for name,digest in results['input_sha256'].items():
            self.assertEqual(hashlib.sha256((root/name).read_bytes()).hexdigest(),digest,name)
        self.assertEqual([x['grid_nodes'] for x in results['cases']],[252,252,1012,4084])
        first,held,medium,scale = results['cases']
        self.assertTrue(first['topology']['feasible'] and held['topology']['feasible'])
        for case in (first,held):
            self.assertLess(case['topology']['cost_equivalent_um2'],case['extra_sizing_control']['cost_equivalent_um2'])
            self.assertGreater(case['topology']['topology_edits'],0)
        self.assertFalse(medium['topology']['feasible'])
        self.assertFalse(scale['uniform']['feasible'])
        self.assertFalse(first['nominal_recheck']['robust']['feasible'])
        self.assertEqual(first['tiny_enumeration']['candidates'],243)
        self.assertGreater(first['tiny_enumeration']['feasible_count'],0)
        self.assertTrue(first['adversarial']['disconnected_geometry']['rejected'])
        for checked in first['ngspice']:
            self.assertLess(checked['voltage_V'],1e-9)
            self.assertLess(checked['signed_branch_current_A'],1e-9)


if __name__ == '__main__':
    unittest.main()
