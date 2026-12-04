"""Render the published recovery circuit using the extracted branch coordinates."""

import argparse
import json
from pathlib import Path


def render(report):
    circuit = report["physical_evidence"]["recovery"]["extracted_circuit"]
    ports = circuit["ports"]
    pitch = int(report["grid"]["die"]["x1"]) // 2

    def x(node):
        return 61 + 510 * node["x"] / (2 * pitch)

    def y(node):
        return (206 if node["y"] == ports["load.VDD"]["y"] else 321) - (43 if node["layer"] == "M2" else 0)

    seam = 316
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="640" height="420" viewBox="0 0 640 420">',
             '<rect width="640" height="420" fill="#faf7ef" rx="14"/>',
             '<g font-family="system-ui,sans-serif" fill="#21353d">',
             '<text x="52" y="46" font-weight="680" font-size="24">Extracted supply and return</text>',
             '<text x="52" y="73" font-size="15">M2 bypasses connect through four drawn V1 cuts</text>',
             '<rect x="61" y="104" width="255" height="243" fill="#ede7d9"/>',
             '<rect x="316" y="104" width="255" height="243" fill="#eee9dc"/>',
             f'<path d="M {seam} 104 v 243" stroke="#43515f" stroke-dasharray="5 5"/>',
             '<text x="81" y="124" font-size="15">Source tile</text>',
             '<text x="454" y="124" font-size="15">IP tile</text>']
    for b in circuit["branches"]:
        a, c = b["a"], b["b"]
        color, width = {"M1": ("#a34027", 6), "M2": ("#126275", 6), "V1": ("#533e5c", 5)}[b["layer"]]
        lines.append(f'<path d="M {x(a):.2f} {y(a)} L {x(c):.2f} {y(c)}" stroke="{color}" stroke-width="{width}"/>')
    for name in sorted(ports):
        pin = ports[name]
        lines.append(f'<circle cx="{x(pin):.2f}" cy="{y(pin)}" r="6" fill="#283a43"/>')
    lines += ['<text x="74" y="231" font-size="15">VDD</text>', '<text x="74" y="343" font-size="15">VSS</text>',
              '<path d="M 69 380 h 21" stroke="#a34027" stroke-width="6"/><text x="98" y="385" font-size="16">M1</text>',
              '<path d="M 184 380 h 21" stroke="#126275" stroke-width="6"/><text x="213" y="385" font-size="16">M2</text>',
              '<path d="M 305 380 h 21" stroke="#533e5c" stroke-width="5"/><text x="334" y="385" font-size="16">V1 connection</text>',
              '<circle cx="488" cy="380" r="6" fill="#283a43"/><text x="503" y="385" font-size="16">Terminal</text>',
              '</g></svg>']
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("svg", type=Path)
    args = parser.parse_args()
    args.svg.write_text(render(json.loads(args.results.read_text())))
