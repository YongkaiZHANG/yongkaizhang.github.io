"""Cross-check the published voltage and current examples against the frozen fixture."""

import json
from pathlib import Path
import unittest


PDN = Path(__file__).resolve().parents[1] / "research" / "adaptive-power-grid"


class PortfolioEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((PDN / "research004c/results.json").read_text())
        cls.methods = {case["id"]: method for case in data["cases"]
                       for method in case["methods"] if method["id"] == "current"}
        cls.shared = cls.methods["shared-trunks"]
        cls.layout = data["layouts"][cls.shared["layout"]]
        cls.article = (PDN / "research-004c.html").read_text().split('id="findings"')[1]

    def test_voltage_budget(self):
        observation = self.shared["observations"]["far-hot"]
        pins = {node["name"]: voltage for node, voltage in
                zip(self.layout["nodes"], observation["voltage"])}
        for load in observation["loads"]:
            ip = load["ip"]
            delivered = 1000 * (pins[ip + ".P"] - pins[ip + ".N"])
            floor = 1000 * load["floor"]
            self.assertIn(f'<th scope="row">{ip.title()}</th><td>{delivered:.3f}</td>'
                          f'<td>{floor:.0f}</td><td>{delivered-floor:.3f}</td>', self.article)

    def test_reversal(self):
        nodes = self.layout["nodes"]
        scale = self.layout["dbu_nm"] / 1000
        index, = [i for i, edge in enumerate(self.layout["edges"])
                  if edge["layer"] == "M1" and nodes[edge["a"]]["net"] == "core.VDD"
                  and [round(nodes[edge[k]]["x"] * scale, 2) for k in ("a", "b")] == [9.75, 18.69]]
        near, far = [self.shared["observations"][case]["current_ma"][index]
                     for case in ("near-hot", "far-hot")]
        self.assertLess(near, 0)
        self.assertGreater(far, 0)
        self.assertIn(f"−{-near:.5f} to +{far:.5f} mA", self.article)

    def test_held_out_shortfall(self):
        method = self.methods["offset-macros"]
        self.assertEqual(method["status"], "search-exhausted")
        self.assertIn(f'{method["probes"]} probes', self.article)
        self.assertIn(f'{method["peak_utilization"]:.2%}', self.article)
        loads = method["observations"]["simultaneous"]["loads"]
        control = next(load for load in loads if load["ip"] == "control")
        self.assertIn(f'{1000*control["voltage"]:.3f} mV against a '
                      f'{1000*control["floor"]:.0f} mV', self.article)


class TopMetalEvidence(unittest.TestCase):
    def test_isolated_paths(self):
        audit = json.loads((PDN / "tt03/audit.json").read_text())
        page = (PDN / "index.html").read_text()
        self.assertIn(f'{audit["met5"]} met5 rectangles and {audit["via4"]:,} via4 cuts', page)
        self.assertEqual(audit["stripes"], {"vccd1": 18, "vssd1": 19})
        total = 0
        for rail in audit["rails"]:
            x, y = rail["x"], rail["y"]
            left, bottom, right, top = rail["bounds"]
            self.assertTrue(left < x < right and bottom < rail["probe"] < top)
            feeds = [0.029 * abs(x-rail[k]) / 3100 + 0.38/4 for k in ("left", "right")]
            access = 0.047 * abs(y-rail["probe"]) / (right-left) + 0.38/2
            path = access + 1 / sum(1/r for r in feeds)
            self.assertAlmostEqual(path, rail["equivalent_ohm"], places=10)
            self.assertIn("".join(f"<td>{value:.4f}</td>" for value in [*feeds, path]), page)
            total += path
        self.assertIn(f"{total:.4f} mV per mA", page)
