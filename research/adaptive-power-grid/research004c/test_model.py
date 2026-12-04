"""Model, geometry, adjoint, and proof regressions for the staged pilot."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from research003.solver import Backend, System
from research004.catalog import Box, Metal

from .fixture import PROFILE, fixtures
from .network import adjoint, extract, independent_connectivity, model
from .physical import independent_readback, layout, save
from .search import BUDGET, mandatory_pin_cut, run_method


class MultiIPTests(unittest.TestCase):
    def setUp(self):
        self.dev,self.hold,self.area,self.via=fixtures()
        self.start=tuple(min(PROFILE.widths(s.layer)) if i<len(self.dev.mandatory) else 0
                         for i,s in enumerate(self.dev.strips))

    def test_declared_fixtures_are_distinct_and_exactly_tiled(self):
        self.assertEqual(self.dev.grid.pitch,3552)
        self.assertEqual(len(self.hold.allocations),7)
        self.assertNotEqual(self.dev.grid.die,self.hold.grid.die)
        self.assertEqual(len({l.domain for l in self.dev.loads}),2)
        self.assertEqual(self.hold.split,"held-out")
        for fixture in (self.dev,self.hold):
            for allocation in fixture.allocations:
                self.assertTrue(allocation.reserved.contains(allocation.actual))
                self.assertTrue(allocation.actual.contains(allocation.pins[0].box))

    def test_optional_ring_and_blockage(self):
        i=len(self.dev.mandatory)
        ring=(*self.start[:i],8,12,12,*self.start[i+3:])
        physical=layout(self.dev,ring)
        self.assertGreater(len(physical.vias),len(layout(self.dev,self.start).vias))
        blocked=(*self.start[:i+6],8,12,12,*self.start[i+9:])
        with self.assertRaisesRegex(ValueError,"blockage"):
            layout(self.dev,blocked)

    def test_removed_via_and_injected_short(self):
        physical=layout(self.dev,self.start)
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/"candidate.gds"
            broken=replace(physical,vias=physical.vias[1:])
            manifest=save(target,self.dev,broken)
            actual,regions,_=independent_readback(target,self.dev,manifest)
            with self.assertRaisesRegex(ValueError,"open or short"):
                independent_connectivity(extract(self.dev,actual),regions)
            dummy=Metal("wrong.VDD","M1",Box(100,890,300,910))
            bad=replace(physical,metals=(*physical.metals,dummy))
            manifest=save(target,self.dev,bad)
            with self.assertRaisesRegex(ValueError,"spacing|width"):
                independent_readback(target,self.dev,manifest)

    def test_placed_ip_and_pin_edit_force_new_extraction(self):
        old=extract(self.dev,layout(self.dev,self.start))
        macro=self.dev.ips[1]
        edit=replace(macro,transform=replace(macro.transform,dx=macro.transform.dx+24))
        names={p.name for p in macro.pins}
        moved=replace(self.dev,ips=(self.dev.ips[0],edit,*self.dev.ips[2:]),
                      mandatory=tuple(replace(s,track=s.track+24) if s.name in names else s
                                      for s in self.dev.mandatory))
        new=extract(moved,layout(moved,self.start))
        self.assertEqual(self.dev.allocations[1].tile_range,moved.allocations[1].tile_range)
        for name in names:
            self.assertEqual(new.ports[name].x,old.ports[name].x+24)
        self.assertNotEqual(new.nodes,old.nodes)
        graph, g, _=model(moved,new)
        self.assertTrue(np.isfinite(Backend(System(graph),"cholmod_fresh").propose(g).voltage).all())

    def test_adjoint_at_shared_trunk_source_return_and_via(self):
        net=extract(self.dev,layout(self.dev,self.start))
        graph,g,ports=model(self.dev,net)
        system=System(graph)
        backend=Backend(system,"cholmod_fresh")
        state=backend.propose(g)
        ip,scenario=1,1
        gradient=adjoint(system,state,ports,ip,scenario)
        edges=[next(i for i,e in enumerate(net.edges) if condition(e)) for condition in (
            lambda e:e.a.net=="core.VDD" and any(n.x==128 for n in (e.a,e.b)),
            lambda e:e.a.net=="core.VSS" and e.layer=="M1",
            lambda e:e.a.net=="core.VDD" and e.layer=="V1" and e.a.x==net.ports["filter.P"].x,
        )]
        # An unrelated fixed-current spur changes its own pin voltage without
        # changing the filter contrast. Check that zero independently as well.
        sensor=next(i for i,e in enumerate(net.edges)
                    if e.layer=="V1" and e.a.net=="core.VDD" and e.a.x==net.ports["sensor.P"].x)
        self.assertAlmostEqual(gradient[sensor],0.,places=12)
        for edge in edges:
            self.assertGreater(abs(gradient[edge]),1e-10)
            step=g[edge]*1e-4
            delta=np.eye(1,len(g),edge).ravel()*step
            pos,neg=ports[ip]
            upper,lower=(backend.propose(g+edit).voltage[:,scenario] for edit in (delta,-delta))
            numeric=((upper[pos]-upper[neg])-(lower[pos]-lower[neg]))/(2*step)
            self.assertAlmostEqual(gradient[edge],numeric,places=7)

    def test_independent_resource_certificates_and_on_demand(self):
        evaluation,status,lower=run_method(self.area,"adjoint")
        self.assertEqual(status,"proven-infeasible")
        self.assertEqual(lower,self.area.area_cap+1)
        self.assertEqual(evaluation.solves,0)
        self.assertEqual(mandatory_pin_cut(self.via)["upper_ma"],Fraction("1.14"))
        self.assertIsNone(mandatory_pin_cut(self.dev))
        trial,status,_=run_method(self.dev,"adjoint")
        self.assertEqual(status,"feasible")
        self.assertLessEqual(len(trial.history),BUDGET)
        self.assertLess(trial.solves,20)
        self.assertTrue(any(row["accepted"] and row["path"]=="cholmod_update" for row in trial.history))


if __name__=="__main__":
    unittest.main()
