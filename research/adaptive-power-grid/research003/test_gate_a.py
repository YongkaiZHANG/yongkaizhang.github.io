import unittest
from dataclasses import replace

import numpy as np

from research002.certify import compress
from research002.circuit import compile_ip
from research002.mesh import Mesh, Workload, load_fixture

from .benchmark import compare, seam_circuit, tile_fixture
from .partition import Partition
from .safety import SafetyVerifier
from .solver import Backend, Graph, System
from .tiles import Box, Instance, Transform, verify_templates


class GateATest(unittest.TestCase):
    def setUp(self):
        self.graph = Graph(((0,2),(2,3),(3,1),(0,1),(0,3)),
                           ((0.,0.),(0.,0.),(-.05,-.01),(.05,.01)),
                           ((0,(1.,.04)),(1,(0.,0.))))
        self.g = np.asarray([2.,3.,5.,1.,0.])
        self.system = System(self.graph)

    def test_signed_batch_rhs_and_factors(self):
        independent = Backend(self.system,'superlu')
        for method in Backend.METHODS:
            backend = Backend(self.system,method)
            old = backend.propose(self.g)
            backend.commit(old)
            g = self.g+np.array([.5,-.4,.1,.2,1.5])
            state = backend.propose(g)
            oracle = independent.propose(g)
            compare(self.system,state,g,oracle)
            # Affine fixed boundary terms propagate through every basis column.
            self.assertTrue(np.all(np.abs(state.rhs-old.rhs).max(axis=0)>0))
            unchanged = backend.propose(self.g)
            np.testing.assert_array_equal(backend.incumbent.g,self.g)
            np.testing.assert_allclose(unchanged.voltage,old.voltage,atol=2e-14)
            if method == 'cholmod_symbolic':
                self.assertIsNone(state.diagnostics['fallback'])  # A new source edge only stamps the diagonal.
        graph = replace(self.graph,ends=self.graph.ends+((4,1),(2,4)),
                        injections=self.graph.injections+((0.,0.),))
        system = System(graph)
        backend = Backend(system,'cholmod_symbolic')
        backend.commit(backend.propose(np.r_[self.g,2.,0.]))
        output = backend.propose(np.r_[self.g,2.,1.])
        self.assertEqual(output.diagnostics['fallback'],'sparsity_pattern_changed')

    def test_long_transactional_stream(self):
        backend=Backend(self.system,'cholmod_update')
        backend.commit(backend.propose(self.g))
        reference=Backend(self.system,'superlu')
        counts=[]
        for i in range(90):
            candidate=self.g.copy()
            candidate[1]+=.5 if i%2 else -.7
            candidate[-1]=.9 if i%5 else 0
            before=backend.incumbent
            result=backend.propose(candidate)
            compare(self.system,result,candidate,reference.propose(candidate))
            if i%4:
                counts.append(result.diagnostics['fallback'])
                if result.diagnostics['fallback'] == 'periodic_refactor':
                    self.assertLessEqual(result.diagnostics['stamp_check_matrix_max_S'], 1e-12)
                    self.assertLessEqual(result.diagnostics['stamp_check_rhs_max_A'], 1e-12)
                    self.assertEqual(result.updates, 0)
                backend.commit(result)
            else:
                self.assertIs(backend.incumbent,before)
        self.assertIn('periodic_refactor',counts)

    def test_periodic_stamp_check_rebuilds_corrupted_state(self):
        for field in ('K', 'rhs'):
            with self.subTest(field=field):
                backend = Backend(self.system, 'cholmod_update')
                original = backend.propose(self.g)
                original.updates = backend.REFRESH_AFTER
                if field == 'K':
                    original.K[0, 0] += 1e-6
                else:
                    original.rhs[0, 1] += 1e-6  # Nonconstant workload column.
                backend.commit(original)
                g = self.g.copy()
                g[1] += .2
                candidate = backend.propose(g)
                fresh = Backend(self.system, 'superlu').propose(g)
                self.assertEqual(candidate.diagnostics['fallback'], 'stamp_drift')
                self.assertGreater(candidate.diagnostics[
                    'stamp_check_matrix_max_S' if field == 'K' else 'stamp_check_rhs_max_A'], 9e-7)
                compare(self.system, candidate, g, fresh)
                self.assertIs(backend.incumbent, original)
                backend.commit(candidate)
                self.assertEqual(backend.incumbent.updates, 0)

    def test_safety_verifier_rejects_malformed_or_partial_workload(self):
        spec = load_fixture()
        workload = Workload(spec['workload'])
        ip = Mesh(spec, spec['cases'][0]).bindings[0].ip
        model = compile_ip(ip)
        package = compress(ip, model, workload)
        verifier = SafetyVerifier(ip, workload, package, model.fingerprint)
        fallback = SafetyVerifier(ip, workload, package, 'stale')
        ports = np.array([[1., 0., 0.], [1., 0., 0.], [0., 0., 0.], [0., 0., 0.]])
        samples = verifier.samples(ports)
        self.assertEqual(verifier.status, 'verified')
        self.assertEqual(verifier.test(samples[::-1])[0], verifier.full(samples))
        self.assertEqual(fallback.test(samples)[1], 'invalid_certificate')

        duplicate = samples.copy()
        duplicate[-1] = samples[0]
        for bad in (samples[:0], samples[:, :-1], samples[0], samples[..., None],
                    np.full_like(samples, np.nan), np.full_like(samples, np.inf),
                    samples.astype(complex) + 1j, samples[1:], duplicate):
            for check in (verifier.full, verifier.test, fallback.test):
                with self.subTest(shape=bad.shape, method=check.__name__):
                    with self.assertRaises(ValueError):
                        check(bad)
        for bad_ports in (ports[:, :-1], ports.T, np.full_like(ports, np.nan)):
            with self.assertRaises(ValueError):
                verifier.samples(bad_ports)

    def test_near_singularity_and_disconnect(self):
        graph=Graph(((0,1),),((0.,),(-1e-15,)),((0,(1.,)),))
        sys=System(graph)
        backend=Backend(sys,'cholmod_update')
        backend.commit(backend.propose([1.]))
        weak=backend.propose([1e-12])
        self.assertEqual(weak.diagnostics['fallback'],'downdate_margin')
        self.assertAlmostEqual(float(weak.voltage[1,0]),.999)
        with self.assertRaisesRegex(ValueError,'Floating'):
            backend.propose([0.])
        self.assertEqual(float(backend.incumbent.g[0]),1.)

    def test_source_to_source_only_change(self):
        backend=Backend(self.system,'cholmod_update')
        first=backend.propose(self.g)
        backend.commit(first)
        new=self.g.copy()
        new[3]=3
        state=backend.propose(new)
        np.testing.assert_allclose(first.voltage,state.voltage,atol=2e-14)
        np.testing.assert_allclose(state.current[3],[3.,.12],atol=1e-14)

    def test_hierarchy_and_seams(self):
        part=Partition(self.system,['L','R','L','R'])
        ref=Backend(self.system,'superlu').propose(self.g)
        for method in ('superlu','cholmod'):
            v,i,_=part.solve(self.g,method)
            np.testing.assert_allclose(v,ref.voltage,atol=1e-13)
            np.testing.assert_allclose(i,ref.current,atol=1e-13)
        config,grid,_,templates=tile_fixture()
        self.assertEqual(seam_circuit(grid,templates)['unmerged_seam_nodes'],4)
        l,r=sorted(templates)
        original=templates[r].west
        for perturbed in (original[:-1],(*original[:-1],replace(original[-1],net='AVSS')),
                          (*original[:-1],replace(original[-1],width=900))):
            with self.assertRaisesRegex(ValueError,'seam'):
                verify_templates(grid,{l:templates[l],r:replace(templates[r],west=perturbed)},config['layers'])
        with self.assertRaisesRegex(ValueError,'blockage'):
            verify_templates(grid,templates,config['layers'],[('M1',Box(8800,37000,9000,38000))])

    def test_integer_geometry_never_moves_fixed_ip(self):
        config,grid,ips,_=tile_fixture()
        a,b,c=grid.allocate(ips)
        self.assertEqual(a.tile_count,20)
        self.assertEqual(a.actual.area,1026000000)
        self.assertEqual(a.reserved.area,1577088000)
        self.assertEqual(b.actual,Box(54600,14000,69000,22250))
        self.assertEqual(c.actual.x1,94500)
        self.assertEqual(grid.index(-1,-1),(-1,-1))
        self.assertEqual(grid.span(Box(0,0,8880,8880)),(0,0,1,1))
        self.assertEqual(grid.span(Box(0,0,8881,5)),(0,0,2,1))
        self.assertEqual(grid.legal_tile((-1,-1)),Box(-500,-500,0,0))
        with self.assertRaisesRegex(ValueError,'exactly representable'):
            replace(grid,dbu_um='.007')
        with self.assertRaisesRegex(ValueError,'off-die'):
            grid.fixed(replace(ips[0],transform=Transform('R0',-1000,0)))
        small=Instance('tiny',Box(0,0,500,500),(),Transform('R0',10,10))
        other=replace(small,name='other',transform=Transform('R0',1000,1000))
        with self.assertRaisesRegex(ValueError,'Quantized'):
            grid.allocate([small,other])
        allocated=grid.movable(ips[1],(1,1))
        self.assertEqual(allocated.keepout.x0,8880)
        self.assertEqual(allocated.actual.area,b.actual.area)
        self.assertEqual(allocated.pins[0].box.area,b.pins[0].box.area)
