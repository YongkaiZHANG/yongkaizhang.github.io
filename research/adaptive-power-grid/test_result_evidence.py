"""Cross-check browser geometry and electrical quantities against the studies."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from research004.catalog import TechnologyProfile
from research004.klayout_check import read_rectangles


ROOT = Path(__file__).parent
DATA = ROOT / "result-data"


def read(path):
    return json.loads(path.read_text())


class DisplayEvidenceTests(unittest.TestCase):
    def test_preview_rectangles_are_exact_gds_readback(self):
        with ZipFile(DATA / "presentation-gds.zip") as archive, TemporaryDirectory() as work:
            for study in ("004a", "004b"):
                layouts = read(DATA / f"results-{study}.json")["layouts"]
                for key, layout in layouts.items():
                    with self.subTest(study=study, layout=key):
                        raw = archive.read(layout["gds"])
                        self.assertEqual(sha256(raw).hexdigest(), layout["sha256"])
                        path = Path(work) / layout["gds"]
                        path.write_bytes(raw)
                        _, entries = read_rectangles(path, layout["manifest"], TechnologyProfile.load(layout["profile"]))
                        rectangles = [dict(layer=e["layer"], net=e["net"], role=e["type"],
                                           box=[b.left, b.bottom, b.right, b.top])
                                      for e, boxes in entries for b in boxes]
                        self.assertEqual(rectangles, layout["rectangles"])

    def test_a_guardband_and_measured_runtimes(self):
        raw = read(ROOT / "research004/results.json")
        data = read(DATA / "results-004a.json")
        for case in data["cases"]:
            guards = raw["current_guardband"].get(case["id"], [])
            self.assertEqual([x["area"] for x in case["guardband"]],
                             [x["reoptimized_area_um2"] for x in guards])
            for row in case["methods"]:
                self.assertIsNone(row["runtime_ms"])
                for state in row.get("observations", {}).values():
                    self.assertTrue(any(i > 0 for i in state["current_ma"]))
                    self.assertTrue(any(i < 0 for i in state["current_ma"]))
                    self.assertAlmostEqual(sum(state["current_ma"]), 0, places=10)

    def test_b_voltage_capacity_kcl_and_status(self):
        published = read(ROOT / "research004b/results.json")
        data = read(DATA / "results-004b.json")
        for case in data["cases"]:
            for row in case["methods"]:
                if case["id"] in published["pilot"]:
                    ref = published["pilot"][case["id"]][row["id"]]
                    self.assertEqual(row["status"], ref["status"])
                    self.assertEqual(row["probes"], ref["solver_probes"])
                    self.assertEqual(row["area"], ref.get("area_um2"))
                if not row.get("layout"):
                    self.assertNotIn("observations", row)
                    continue
                layout = data["layouts"][row["layout"]]
                self.assertEqual(set(row["observations"]), set(case["scenarios"]))
                nodes = layout["nodes"]
                count = len(nodes)
                terminal = {node["name"]: i for i, node in enumerate(nodes) if "." in node["name"]}
                worst = 1.
                for scenario, state in row["observations"].items():
                    self.assertEqual(len(state["voltage"]), count)
                    self.assertEqual(len(state["current_ma"]), len(layout["edges"]))
                    net = [0.] * count
                    for branch, current in zip(layout["edges"], state["current_ma"], strict=True):
                        a, b = branch["a"], branch["b"]
                        net[a] += current
                        net[b] -= current
                        self.assertGreater(branch["capacity_ma"], 0)
                        drop = state["voltage"][a] - state["voltage"][b]
                        if abs(current) > 1e-8:
                            self.assertGreater(drop * current, 0)
                    i = float(case["scenarios"][scenario].split()[0])
                    for j, node in enumerate(nodes):
                        expected = {"source.VDD": i,"load.VDD": -i,"source.VSS": -i,"load.VSS": i}
                        self.assertAlmostEqual(net[j], expected.get(node["name"], 0), places=9)
                    supply = state["voltage"][terminal["load.VDD"]]
                    return_ = state["voltage"][terminal["load.VSS"]]
                    self.assertAlmostEqual(supply-return_, state["delivered_v"], places=10)
                    worst = min(worst, state["delivered_v"])
                self.assertAlmostEqual(row["margin_mv"], (worst - published["limit_v"]) * 1000, places=7)
