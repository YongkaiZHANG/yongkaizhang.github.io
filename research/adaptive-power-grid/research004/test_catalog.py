from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import klayout.db as kdb

from .catalog import Box, Metal, TechnologyProfile, ViaArray, verify
from .klayout_check import export_gds, inspect
from .synthesis import fixtures, fragments, legal_options, synthesize


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.synthetic = TechnologyProfile.load("explicit-caps-v1")
        self.public = TechnologyProfile.load("freepdk45-r173-rectangles-v1")
        self.bound = Box(0, 0, 500, 300)

    def geometry(self, profile, metals, expected=(), vias=(), obstacles=()):
        with TemporaryDirectory() as tmp:
            gds = Path(tmp) / "probe.gds"
            manifest = export_gds(gds, profile, self.bound, metals, vias, obstacles)
            computed = verify(profile, self.bound, metals, vias, obstacles)
            reference = inspect(gds, manifest, profile)
            self.assertEqual(computed["violations"], sorted(expected))
            self.assertEqual(reference["violations"], sorted(expected))
            if not expected or expected == ("density",):
                self.assertEqual(reference, computed)
        return computed

    def altered_gds(self, alter, message):
        metals = [Metal("A", "M1", Box(0, 20, 200, 36))]
        with TemporaryDirectory() as tmp:
            gds = Path(tmp) / "hostile.gds"
            manifest = export_gds(gds, self.synthetic, self.bound, metals)
            layout = kdb.Layout()
            layout.read(str(gds))
            alter(layout, layout.top_cell(), manifest)
            layout.write(str(gds))
            with self.assertRaisesRegex(ValueError, message):
                inspect(gds, manifest, self.synthetic)

    def test_unmapped_and_duplicate_mappings(self):
        def extra(layout, top, manifest):
            top.shapes(layout.layer(1, 200)).insert(kdb.Box(20, 70, 50, 80))

        def same_pair(layout, top, manifest):
            manifest.append(dict(manifest[-1]))

        def same_group(layout, top, manifest):
            top.shapes(layout.layer(1, 200)).insert(kdb.Box(20, 70, 50, 80))
            manifest.append(dict(manifest[-1], gds=[1, 200]))

        for alter, message in ((extra, "Unmapped populated"), (same_pair, "Duplicate manifest GDS"),
                               (same_group, "Duplicate manifest geometry")):
            with self.subTest(alter=alter.__name__):
                self.altered_gds(alter, message)

    def test_boundary_must_be_one_positive_rectangle(self):
        def second_box(layout, top, manifest):
            top.shapes(layout.layer(100, 0)).insert(kdb.Box(490, 10, 510, 50))

        def boundary_polygon(layout, top, manifest):
            layer = top.shapes(layout.layer(100, 0))
            layer.clear()
            layer.insert(kdb.Polygon([kdb.Point(0, 0), kdb.Point(500, 0), kdb.Point(500, 300),
                                      kdb.Point(200, 300), kdb.Point(200, 100), kdb.Point(0, 100)]))

        self.altered_gds(second_box, "exactly one GDS boundary")
        self.altered_gds(boundary_polygon, "Unsupported GDS shape")

    def test_path_text_and_hierarchy_are_rejected(self):
        def inject_path(layout, top, manifest):
            top.shapes(layout.layer(1, 1)).insert(kdb.Path([kdb.Point(0, 70), kdb.Point(200, 70)], 12))

        def inject_text(layout, top, manifest):
            top.shapes(layout.layer(1, 1)).insert(kdb.Text("AMBIGUOUS", kdb.Trans(40, 70)))

        def inject_cell(layout, top, manifest):
            child = layout.create_cell("HIDDEN")
            child.shapes(layout.layer(1, 200)).insert(kdb.Box(20, 70, 50, 80))
            top.insert(kdb.CellInstArray(child.cell_index(), kdb.Trans()))

        self.altered_gds(inject_path, "Unsupported GDS shape")
        self.altered_gds(inject_text, "Unsupported GDS shape")
        self.altered_gds(inject_cell, "one flat GDS top cell")

    def test_per_layer_caps_unslotted_and_minimum(self):
        for layer, minimum, limit, violation in (("M1", 8, 16, "unslotted_max_dbu"),
                                                 ("M2", 12, 28, "hard_max_dbu")):
            for width, errors in ((minimum - 1, ("min_width",)), (minimum, ()), (limit, ()),
                                  (limit + 1, (violation,))):
                with self.subTest(layer=layer, width=width):
                    self.geometry(self.synthetic, [Metal("A", layer, Box(0, 20, 200, 20 + width))], errors)
        self.assertEqual(self.synthetic.width_errors("M1", 20), {"unslotted_max_dbu"})
        self.assertEqual(self.synthetic.width_errors("M1", 21), {"unslotted_max_dbu", "hard_max_dbu"})
        self.assertEqual(self.public.width_errors("M1", 65), {"design_budget_dbu"})
        self.assertEqual(self.public.data["layers"]["M1"]["hard_max_dbu"]["status"], "unavailable")
        self.assertEqual(self.synthetic.data["layers"]["M2"]["unslotted_max_dbu"]["status"], "explicitly_absent")

    def test_wide_spacing_strict_thresholds(self):
        def probe(width, length, gap, expected):
            next_y = 20 + width + gap
            pair = [Metal("A", "M1", Box(0, 20, length, 20 + width)),
                    Metal("B", "M1", Box(0, next_y, length, next_y + 26))]
            self.geometry(self.public, pair, expected)

        for width, length, gap, expected in ((36, 361, 26, ()), (37, 360, 26, ()),
                                              (37, 361, 35, ("spacing",)), (37, 361, 36, ())):
            probe(width, length, gap, expected)
        # Higher public thresholds are pinned, but excluded by the fixture's width budget.
        for width, length, rule in ((109, 121, 108), (201, 721, 200), (361, 1081, 360), (601, 1601, 600)):
            self.assertEqual(self.public.spacing("M1", width, length, length), rule)

    def test_whole_polygon_width_union_and_net_isolation(self):
        layer = "M1"
        a = Metal("D0.VDD", layer, Box(0, 10, 250, 20))
        b = Metal("D0.VDD", layer, Box(250, 10, 500, 20))
        self.assertEqual(self.geometry(self.synthetic, [a, b])["union_area_dbu2"], 5000)
        self.geometry(self.synthetic, [a, Metal(a.net, layer, Box(0, 17, 250, 27))], ("unslotted_max_dbu",))
        self.geometry(self.synthetic, [a, Metal(a.net, layer, Box(35, 18, 75, 29))], ("nonrectangular_scope",))
        self.geometry(self.synthetic, [a, Metal("D1.VDD", layer, Box(40, 20, 210, 26))], ("min_width", "short"))

    def test_sliding_density_window_crosses_seam(self):
        metals = [Metal(str(i), "M1", Box(185, y, 315, y+16)) for i, y in enumerate((10, 38))]
        result = self.geometry(self.synthetic, metals, ("density",))
        self.assertEqual(result["peak_density"]["M1"], Fraction(2, 3))
        # Neither region clipped to the seam at x=250 has enough metal to violate this window.
        self.assertLess(Fraction(65 * 32, 120 * 48), Fraction(5, 8))

    def test_cut_enclosure_on_both_layers_array_size_and_cut_spacing(self):
        m1 = Metal("A", "M1", Box(0, 20, 200, 36))
        m2 = Metal("A", "M2", Box(0, 18, 200, 42))
        via = ViaArray("A", "V1", 20, 22, 1, 2)
        self.geometry(self.synthetic, [m1, m2], vias=[via])
        self.geometry(self.synthetic, [m1, m2], ("via_enclosure",), vias=[ViaArray("A", "V1", 20, 26, 1, 2)])
        self.geometry(self.synthetic, [m1, m2], ("via_enclosure",), vias=[ViaArray("B", "V1", 20, 22, 1, 2)])
        self.geometry(self.synthetic, [m1, m2], ("via_array",), vias=[ViaArray("A", "V1", 20, 22, 1, 3)])
        self.geometry(self.synthetic, [m1, m2], ("via_spacing",),
                      vias=[via, ViaArray("A", "V1", 27, 22, 1, 1)])
        self.geometry(self.public, [Metal("A", layer, Box(0, 80, 460, 144)) for layer in ("M1", "M2")],
                      vias=[ViaArray("A", "V1", 100, 88, 1, 1)])
        self.geometry(self.public, [Metal("A", layer, Box(0, 80, 460, 144)) for layer in ("M1", "M2")],
                      ("via_enclosure",), vias=[ViaArray("A", "V1", 10, 80, 1, 1)])

    def test_readback_detects_unapproved_array_pitch(self):
        class SpreadVia(ViaArray):
            def cuts(self, profile):
                return Box(20, 22, 24, 26), Box(20, 31, 24, 35)

        metals = [Metal("A", "M1", Box(0, 20, 200, 36)),
                  Metal("A", "M2", Box(0, 18, 200, 42))]
        with TemporaryDirectory() as tmp:
            gds = Path(tmp) / "pitch.gds"
            manifest = export_gds(gds, self.synthetic, self.bound, metals,
                                  [SpreadVia("A", "V1", 20, 22, 1, 2)])
            self.assertEqual(inspect(gds, manifest, self.synthetic)["violations"], ["via_configuration"])

    def test_narrow_corridor_and_obstacle_context(self):
        f = fixtures()[2]
        self.assertEqual([o.width for o in legal_options(self.synthetic, f, f.tracks[0])], [8, 12, 16])
        self.assertEqual([o.width for o in legal_options(self.synthetic, f, f.tracks[1])], [8, 12])
        metal = Metal("D0.VDD", "M1", Box(0, 28, 400, 44))
        self.geometry(self.synthetic, [metal], ("obstacle_clearance",), obstacles=f.obstacles)
        self.geometry(self.synthetic, [Metal("D0.VDD", "M1", Box(0, -1, 400, 7))], ("corridor",))


class SynthesisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = [(f, synthesize(f)[0]) for f in fixtures()]

    def test_cut_and_parallel_recovery(self):
        f, recovery = self.cases[0]
        self.assertEqual(recovery["width_only"]["counts"]["robust_feasible"], 0)
        winner = recovery["topology"]["winner"]
        self.assertEqual(winner["tracks_used"], 4)
        self.assertEqual(winner["union_area_um2"], Fraction("0.12"))
        self.assertEqual(winner["worst_margin_v"], Fraction("0.028"))
        self.assertEqual(winner["peak_current_utilization"], 1)
        self.assertEqual(list(winner["voltages"]["peak"]["D0"].values()),
                         [Fraction(".984"), Fraction(".016"), Fraction(".968")])
        self.assertEqual(sum(m.box.area for m in fragments(winner["assignment"], f)), 19200)
        _, impossible = self.cases[1]
        # Independent arithmetic bound: two tracks, each at most 16 DBU at 0.5 mA/DBU.
        self.assertEqual(impossible["rail_cut_upper_ma"], {"D0.VDD": 16, "D0.VSS": 16})
        self.assertGreater(self.cases[1][0].workloads_ma["peak"][0], 16)
        self.assertIsNone(impossible["topology"]["winner"])

    def test_current_guardband_reranks_saturated_layout(self):
        case, baseline = self.cases[0]
        result, _ = synthesize(case, (Fraction(0), Fraction(1, 100), Fraction(1, 10)))
        zero, small, ten_percent = result["current_guardband"]
        self.assertEqual(zero["topology_feasible"], baseline["topology"]["counts"]["robust_feasible"])
        self.assertEqual(zero["reoptimized_assignment"], baseline["topology"]["winner"]["assignment"])
        self.assertFalse(small["nominal_layout_passes"])
        self.assertEqual(small["nominal_derated_utilization"], Fraction(100, 99))
        self.assertEqual(small["topology_feasible"], 0)
        self.assertIsNone(small["reoptimized_area_um2"])
        self.assertEqual(ten_percent["topology_feasible"], 0)
        public, _ = synthesize(self.cases[4][0], (Fraction(1, 100),))
        guarded = public["current_guardband"][0]
        self.assertFalse(guarded["nominal_layout_passes"])
        self.assertEqual(guarded["reoptimized_area_um2"], Fraction("0.504"))
        self.assertLessEqual(guarded["reoptimized_derated_utilization"], 1)

    def test_shared_track_conflict_and_public_catalog(self):
        _, shared = self.cases[3]
        self.assertTrue(all(v > 12 for v in shared["rail_cut_upper_ma"].values()))
        self.assertEqual(shared["topology"]["counts"]["robust_feasible"], 0)
        # Each domain needs two supply tracks at peak, but there are only three in all.
        self.assertEqual(len([t for t in self.cases[3][0].tracks if t.eligible_nets[0].endswith(".VDD")]), 3)
        _, public = self.cases[4]
        self.assertEqual(public["topology"]["winner"]["union_area_um2"], Fraction(".48"))
        self.assertEqual(public["topology"]["winner"]["worst_margin_v"], Fraction(".0408"))


if __name__ == "__main__":
    unittest.main()
