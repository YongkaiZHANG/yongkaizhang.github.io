"""Cross-check the published voltage and current examples against the frozen fixture."""

import json
from pathlib import Path
import unittest


PDN = Path(__file__).resolve().parents[1] / "research" / "adaptive-power-grid"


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

    def test_strap_profiles(self):
        profiles = json.loads((PDN / "tt03/profiles.json").read_text())
        audit = json.loads((PDN / "tt03/audit.json").read_text())
        page = (PDN / "index.html").read_text()
        self.assertEqual(set(profiles), {"Distributed", "Central", "Left feed only"})
        for name, rails in profiles.items():
            peaks = []
            for sign, info in zip((1, -1), audit["rails"]):
                taps = rails[info["net"]]
                self.assertEqual(len(taps), 112)
                self.assertEqual(sum(t["load_ma"] > 0 for t in taps), 28 if name == "Central" else 112)
                self.assertAlmostEqual(sum(t["load_ma"] for t in taps), 1.0, places=8)
                # Reconstruct the met5 potentials from met4, then check every segment.
                def metal(t):
                    return t["loss_mv"] - 0.19*t["load_ma"]
                for a, b in zip(taps, taps[1:]):
                    self.assertLess(a["x_um"], b["x_um"])
                    resistance = 0.029*(b["x_um"]-a["x_um"])/3.1
                    self.assertAlmostEqual(metal(b)-metal(a), sign*resistance*a["rightward_ma"], places=7)
                    self.assertAlmostEqual(a["rightward_ma"]-b["rightward_ma"], sign*b["load_ma"], places=7)
                if name == "Left feed only":
                    self.assertAlmostEqual(taps[-1]["rightward_ma"], 0)
                else:
                    self.assertLess(sign*taps[-1]["rightward_ma"], 0)
                peaks.append(max(t["loss_mv"] for t in taps))
            self.assertIn(f'{name}</th><td>{peaks[0]:.3f}</td><td>{peaks[1]:.3f}</td>', page)
