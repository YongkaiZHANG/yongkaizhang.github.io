from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .benchmark import eco_trace
from .compare import PROBE_BUDGET, compare, prepare
from .fixture import Option
from .reference import rail_oracle


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.path = Path(tmp.name)
        cls.catalog, cls.responses, cls.error = prepare(cls.path)
        cls.results, _ = compare(cls.catalog, cls.responses)

    def test_adjoint_matches_independent_central_difference(self):
        eps = Fraction(1, 100000)
        for option in (Option(12, 12), Option(16, 28), Option(12, 0)):
            for layer in ("M1", "M2"):
                if layer == "M2" and not option.m2:
                    continue
                m, n = (eps, 0) if layer == "M1" else (0, eps)
                above = rail_oracle(Option(option.m1 + m, option.m2 + n), 1)[0]
                below = rail_oracle(Option(option.m1 - m, option.m2 - n), 1)[0]
                self.assertAlmostEqual(float((above - below) / (2 * eps)),
                                       self.responses[0][option].d_r_d_w[layer], places=9)

    def test_finite_milp_matches_exhaustive_and_observations(self):
        self.assertEqual(len(self.catalog), 81)
        self.assertLess(self.error, 1e-8)
        row = self.results["parallel-recovery"]
        self.assertEqual(row["exhaustive_reference"]["feasible_designs"], 10)
        self.assertEqual(row["highs_option_milp"]["area_um2"], Fraction("2.8761"))
        self.assertLess(row["highs_option_milp"]["area_um2"], row["uniform"]["area_um2"])
        for method in ("projected_adjoint", "dcfo_continuation", "dcfo_direct"):
            self.assertEqual(row[method]["status"], "feasible")
            self.assertLessEqual(row[method]["solver_probes"], PROBE_BUDGET)

    def test_capacity_certificate_and_partial_continuation_distinction(self):
        rail = self.results["capacity-infeasible"]["dcfo_continuation"]
        self.assertEqual(rail["status"], "proven-infeasible")
        self.assertEqual(rail["capacity_upper_a"], Fraction(".0076"))
        voltage = self.results["voltage-infeasible"]
        self.assertEqual(voltage["exhaustive_reference"]["status"], "proven-infeasible")
        self.assertEqual(voltage["dcfo_continuation"]["status"], "search-exhausted")
        self.assertGreater(voltage["dcfo_continuation"]["alpha_reached"], 0)
        self.assertLess(voltage["dcfo_continuation"]["alpha_reached"], 1)

    def test_extracted_width_changes_reuse_sparse_factors(self):
        trace = eco_trace(self.path)
        self.assertEqual(trace[0]["path"], "cholmod_fresh")
        self.assertTrue(any(row["updates"] > 0 for row in trace[1:]))


if __name__ == "__main__":
    unittest.main()
