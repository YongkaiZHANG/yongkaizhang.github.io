"""Render two exact DBU-to-scale plan views of the selected synthetic designs."""

import argparse
import json
from pathlib import Path


def render(results):
    names = (("parallel-recovery", "Parallel recovery · 12 mA"),
             ("narrow-corridor", "Local keepout · 11 mA"))
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="640" height="524" viewBox="0 0 640 524">',
             '<rect width="640" height="524" rx="14" fill="#faf7f0"/>',
             '<g font-family="system-ui,sans-serif" fill="#1e3341">']
    scale = 1.26
    for i, (name, title) in enumerate(names):
        case = results["cases"][name]
        fixture = case["fixture"]
        origin_x, origin_y = 63, 209 + i*219

        def rect(box, fill, opacity="1"):
            x, y = origin_x + scale*box["x0"], origin_y - scale*box["y1"]
            w, h = scale*(box["x1"]-box["x0"]), scale*(box["y1"]-box["y0"])
            return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}" opacity="{opacity}"/>'

        lines += [f'<text x="63" y="{41+i*219}" font-size="21" font-weight="680">{title}</text>',
                  rect(fixture["boundary"], "#ebe6d9")]
        seam = origin_x + fixture["tile_width"]*scale
        for t in fixture["tracks"]:
            line_y = origin_y - t["y"]*scale
            lines.append(f'<path d="M {origin_x} {line_y:.2f} h 504" stroke="#68808b" stroke-dasharray="3 4"/>')
        for s in case["topology"]["winner"]["assignment"]:
            low = s["track"]["y"] - s["width"]//2
            color = "#ae471f" if s["net"].endswith("VDD") else "#126579"
            lines.append(rect({"x0": 0, "x1": 400, "y0": low, "y1": low+s["width"]}, color))
        for obstacle in fixture["obstacles"]:
            lines.append(rect(obstacle["box"], "#473749"))
        lines.append(f'<path d="M {seam} {origin_y-155} v 157" stroke="#182d39" stroke-width="1.5" stroke-dasharray="5 6"/>')
        for x, label in ((origin_x, "0"), (seam, "0.5"), (origin_x + 504, "1 µm")):
            lines.append(f'<text x="{x}" y="{origin_y+21}" text-anchor="middle" font-size="16">{label}</text>')
    for x, color, label in ((63, "#ae471f", "Supply"), (197, "#126579", "Return"), (328, "#473749", "Keepout")):
        lines += [f'<rect x="{x}" y="485" width="16" height="13" fill="{color}"/>',
                  f'<text x="{x+25}" y="497" font-size="17">{label}</text>']
    lines += ['<path d="M 458 491 h 20" stroke="#182d39" stroke-width="2" stroke-dasharray="4 3"/>',
              '<text x="487" y="497" font-size="17">Tile seam</text>', '</g>', '</svg>']
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("svg", type=Path)
    arguments = parser.parse_args()
    arguments.svg.write_text(render(json.loads(arguments.results.read_text())))
