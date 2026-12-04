from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from research004.klayout_check import export_gds, inspect

from .extract import cut_capacity, extract, pass_limits, solve
from .fixture import ALLOCATION, DIE, GRID, PROFILE, Option, PINS, geometry, materialize
from .reference import rail_oracle, spice_reference


class ExtractedModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gds = Path(self.tmp.name) / "route.gds"
        self.design = (Option(16, 28), Option(12, 12))

    def test_invalid_load_and_acceptance_vectors(self):
        manifest, _ = materialize(self.gds, self.design)
        circuit = extract(self.gds, manifest)
        for loads in ([], [-1], [float("nan")], [float("inf")], [[1]]):
            with self.subTest(loads=loads), self.assertRaises(ValueError):
                solve(circuit, loads)
        for values in (([], []), ([1], [0, 0]), ([1, float("nan")], [0, 0]), ([1], [-1])):
            with self.subTest(values=values), self.assertRaises(ValueError):
                pass_limits(*values)
        self.assertTrue(pass_limits([.94], [1]))
        self.assertFalse(pass_limits([.94 - 1e-12], [1]))
        self.assertFalse(pass_limits([.94], [1 + 1e-12]))

    def test_manifest_and_pins_must_match_physical_rails(self):
        manifest, _ = materialize(self.gds, self.design)
        with self.assertRaisesRegex(ValueError, "correctly named terminal"):
            extract(self.gds, manifest, pins=(replace(PINS[0], net="VSS"), *PINS[1:]))
        relabel = {"VDD": "VSS", "VSS": "VDD"}
        changed = [dict(entry, net=relabel[entry["net"]]) if "net" in entry else entry for entry in manifest]
        with self.assertRaisesRegex(ValueError, "physical terminal connectivity"):
            extract(self.gds, changed)

    def test_tile_pitch_and_actual_pins(self):
        self.assertEqual(GRID.pitch, 3552)
        self.assertEqual(ALLOCATION.tile_range, (1, 0, 2, 1))
        self.assertEqual(ALLOCATION.actual.x0, 6876)
        self.assertEqual(ALLOCATION.pins[0].box.x0, 6980)
        self.assertFalse(any(v % PROFILE.grid for v in vars(ALLOCATION.actual).values()))

    def test_multilayer_and_transfer_against_independent_oracles(self):
        for transfer in (False, True):
            with self.subTest(transfer=transfer):
                manifest, _ = materialize(self.gds, self.design, transfer=transfer)
                circuit = extract(self.gds, manifest)
                self.assertEqual(sum(b.layer == "V1" for b in circuit.branches), 4)
                loads = (Fraction(".0006"), Fraction(".0015"))
                for method in ("superlu", "cholmod_fresh"):
                    state, deltas, values = solve(circuit, loads, method)
                    for i, load in enumerate(loads):
                        supply, return_ = (rail_oracle(option, load, transfer) for option in self.design)
                        self.assertAlmostEqual(deltas[i], float(1 - supply[0] - return_[0]), places=12)
                        self.assertAlmostEqual(values[i], float(max(supply[1], return_[1])), places=12)
                        via = [j for j, b in enumerate(circuit.branches) if b.layer == "V1"]
                        currents = sorted(abs(state.current[j, i]) for j in via)
                        expected = sorted([float(supply[2]), float(return_[2])] * 2)
                        for a, b in zip(currents, expected, strict=True):
                            self.assertAlmostEqual(a, b, places=12)
                self.assertAlmostEqual(spice_reference(self.design, loads[1], transfer), deltas[1], places=12)

    def test_missing_via_leaves_a_geometry_valid_open(self):
        metal, vias = geometry(self.design, transfer=True)
        manifest = export_gds(self.gds, PROFILE, DIE, metal, vias[1:])
        self.assertFalse(inspect(self.gds, manifest, PROFILE)["violations"])
        with self.assertRaisesRegex(ValueError, "Physical rail open"):
            extract(self.gds, manifest)

    def test_cut_bound_on_mandatory_transfer(self):
        manifest, _ = materialize(self.gds, self.design, transfer=True)
        circuit = extract(self.gds, manifest)
        self.assertEqual(cut_capacity(circuit, "VDD"), Fraction(".00114"))

    def test_gds_records_different_optional_bypass_topologies(self):
        one = (Option(16, 28), Option(12, 0))
        manifest, _ = materialize(self.gds, one)
        circuit = extract(self.gds, manifest)
        self.assertEqual(sum(b.layer == "V1" for b in circuit.branches), 2)
        no_bypass = (Option(16, 0), Option(12, 0))
        manifest, _ = materialize(self.gds, no_bypass)
        circuit = extract(self.gds, manifest)
        self.assertEqual(len(circuit.branches), 2)


if __name__ == "__main__":
    unittest.main()
