"""Reproduce the TT03 upper-metal audit. Python 3.12, klayout==0.30.14, ngspice.
Run python extract.py [--check] from this folder. Inputs are cached outside the repo.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from urllib.request import urlopen

import klayout.db as k

REV = "b2fae94bfc1c06b789efb840b2af60144351be3b"
ROOT = f"https://raw.githubusercontent.com/TinyTapeout/tinytapeout-03/{REV}/"
HASH = {
    "def/user_project_wrapper.def": "53f88a3f9f072f77b5726d0aeb2b9e13ce5a94322a767efd5b382fb1c8de3336",
    "gds/user_project_wrapper.gds.gz": "71293b312b62b0a6b5daa5757aefdb1aed60c91d50384d4598e6ec14f281fb0e",
}
# SKY130 public RC extraction table 91. Ohms/square and ohms/cut.
M4, M5, CUT = .047, .029, .380
DIR = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fetch(name, cache):
    path = cache / Path(name).name
    data = path.read_bytes() if path.exists() else urlopen(ROOT + name, timeout=120).read()
    require(sha256(data).hexdigest() == HASH[name], f"Wrong input digest for {name}")
    if not path.exists():
        path.write_bytes(data)
    return path


def parse(text):
    """Only this DEF's Manhattan SPECIALNETS and centered generated via templates."""
    require("UNITS DISTANCE MICRONS 1000 ;" in text, "unexpected DEF units")
    vias = {}
    for name, rows, cols in re.findall(
            r"- (\w+) \+ VIARULE M4M5_PR \+ CUTSIZE 800 800  \+ LAYERS met4 via4 met5"
            r"  \+ CUTSPACING 800 800  \+ ENCLOSURE [\d ]+\+ ROWCOL (\d+) (\d+)", text):
        vias[name] = int(rows), int(cols)
    cuts, top, rings = [], [], []
    stripes = defaultdict(list)
    for line in text.split("SPECIALNETS 8 ;")[1].split("END SPECIALNETS")[0].splitlines():
        p = line.replace("+ ROUTED", "NEW").split()
        if not p or p[0] == ";":
            continue
        if p[0] == "-":
            net = p[1]
            continue
        require(p[0] == "NEW" and p[4] == "SHAPE", line)
        layer, width, kind = p[1], int(p[2]), p[5]
        x, y = map(int, p[7:9])
        if width == 0:
            rows, cols = vias[p[10]]
            for i in range(cols):
                for j in range(rows):
                    a, b = x + (2*i+1-cols)*800, y + (2*j+1-rows)*800
                    cuts.append((a-400, b-400, a+400, b+400))
            if kind == "STRIPE":
                stripes[net, y].append((x, rows*cols))
        else:
            u, v = map(int, p[11:13])
            require(width == 3100, line)
            if layer == "met5" and y == v:
                top.append((x, y-1550, u, y+1550))
            elif layer == "met4" and x == u and kind == "RING":
                rings.append((x-1550, y, x+1550, v))
            else:
                raise ValueError(line)
    return top, cuts, rings, stripes


def read_gds(path):
    layout = k.Layout()
    options = k.LoadLayoutOptions()
    layers = k.LayerMap()
    for i, pair in enumerate([(71, 20), (71, 44), (72, 20)]):
        layers.map(k.LayerInfo(*pair), i)
    options.set_layer_map(layers, False)
    layout.read(str(path), options)
    cell = layout.top_cell()
    require(layout.dbu == .001 and cell.name == "user_project_wrapper", "unexpected GDS")
    return [k.Region(cell.begin_shapes_rec(layout.layer(*pair))).merged()
            for pair in [(71, 20), (71, 44), (72, 20)]]


def box_tuple(box):
    return box.left, box.bottom, box.right, box.top


def verify(parsed, regions):
    top, cuts, rings, stripes = parsed
    m4, via, m5 = regions
    for name, boxes, region in [('met5', top, m5), ('via4', cuts, via)]:
        actual = Counter(box_tuple(p.bbox()) for p in region.each() if p.is_box())
        require(region.count() == len(boxes) and actual == Counter(boxes), name + " DEF/GDS mismatch")
    require((k.Region([k.Box(*r) for r in rings]) - m4).is_empty(), "missing ring metal")
    require((via-m4).is_empty() and (via-m5).is_empty(), "unlanded via4")
    for contacts in stripes.values():
        require(sum(n == 4 for _, n in contacts) == 2, "missing ring tap")

def negative_control(parsed, regions):
    via = regions[1]
    cuts = parsed[1]
    missing = via - k.Region(k.Box(*cuts[0]))
    require(missing.count() == len(cuts)-1, "negative control did not remove one cut")
    try:
        verify(parsed, [regions[0], missing, regions[2]])
    except ValueError as exc:
        require(str(exc) == "via4 DEF/GDS mismatch", "unexpected rejection")
    else:
        raise ValueError("missing via4 cut escaped detection")


def sample(net, x, y, parsed, m4):
    contacts = parsed[3][net, y]
    left, right = sorted(a for a, n in contacts if n == 4)
    require((x, 2) in contacts and left < x < right, "missing selected access")
    pin, = [p for p in m4.each() if p.bbox().contains(k.Point(x, y))]
    box = pin.bbox()
    probe = 1845180  # chosen cross-section, not a measured power pin
    require(pin.is_box() and box.width() == 1600 and box.bottom < probe < box.top, "bad access strip")
    rl, rr = [M5*abs(x-a)/3100 + CUT/4 for a in (left, right)]
    access = CUT/2 + M4*abs(y-probe)/box.width()
    return dict(net=net, x=x, y=y, probe=probe, bounds=box_tuple(box),
                left=left, right=right, left_ohm=rl, right_ohm=rr,
                access_ohm=access, equivalent_ohm=rl*rr/(rl+rr)+access)


def reference(rails):
    """Compare the two parallel-feed reductions with a SPICE nodal solve."""
    lines = ["TT03 isolated test loop", "Itest p n 1m"]
    for node, rail in zip("pn", rails):
        for side in ("left", "right"):
            tap = node + side
            for i in range(4):
                lines.append(f"R{tap}{i} {tap} 0 {CUT}")
            length = abs(rail[side]-rail["x"])/1000
            lines.append(f"R{tap}5 {tap} {node}5 {M5*length/3.1}")
        for i in range(2):
            lines.append(f"R{node}v{i} {node}5 {node}4 {CUT}")
        length = abs(rail["y"]-rail["probe"])/1000
        lines.append(f"R{node}a {node} {node}4 {M4*length/1.6}")
    lines += [".control", "op", "set numdgt=14", "print v(n)-v(p)", "quit", ".endc", ".end"]
    deck = "\n".join(lines)+"\n"
    out = subprocess.check_output(["ngspice", "-b"], input=deck, text=True)
    drop = float(re.search(r"v\(n\)\s*-\s*v\(p\)\s*=\s*(\S+)", out).group(1))
    require(abs(drop*1000 - sum(r["equivalent_ohm"] for r in rails)) < 1e-8, "SPICE mismatch")
    return deck


def figures(parsed, regions, rails):
    """Two original diagrams in micrometres. The detail clips the actual drawing layers."""
    def canvas(title):
        return [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 384" font-family="system-ui,sans-serif">',
                f'<title>{title}</title><rect width="480" height="384" fill="#10263a"/>',
                f'<text x="24" y="33" font-weight="600" font-size="18" fill="#fff">{title}</text>']

    def label(page, x, y, text, color="#e1edf6"):
        page.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="15">{text}</text>')

    def finish(page):
        return "\n".join(page + ["</svg>", ""])

    overview = canvas("Met5   /   wrapper routing")
    # Position and linewidth follow DEF. The selected pair is marked at right.
    overview.append('<svg x="20" y="51" width="247" height="295" viewBox="-50000 -3560000 3020000 3600000">')
    for x, y, u, v in parsed[0]:
        key = next((net for net, cy in parsed[3] if 2*cy == y+v), None)
        color = {"vccd1":"#62e3cd", "vssd1":"#ffc06b", None:"#b4c6de"}[key]
        overview.append(f'<rect x="{x}" y="{-v}" width="{u-x}" height="{v-y}" fill="{color}"/>')
    overview.append('</svg>')
    label(overview, 289, 85, "18   vccd1", "#62e3cd")
    label(overview, 289, 111, "19   vssd1", "#ffc06b")
    label(overview, 289, 137, "16   ring bars")
    overview.append('<path d="M259 194h22" stroke="white" stroke-width="2"/>')
    label(overview, 289, 199, "Selected pair")
    label(overview, 289, 255, "185 µm pitch")
    label(overview, 289, 281, "3.10 µm width")
    label(overview, 22, 370, "Tiny Tapeout 3   ·   SKY130   ·   72/20")

    detail = canvas("Met4 / via4 / met5   ·   local access")
    # SVG y is downward. Clip the selected upper layers to a 44 by 30 µm window.
    window = k.Box(1456000, 1830180, 1500000, 1860180)
    detail.append('<svg x="20" y="47" width="440" height="300" viewBox="1456000 -1860180 44000 30000">')
    for region, color in zip([regions[0], regions[2], regions[1]], ["#9aafff", None, "#ffffff"]):
        for shape in sorted(box_tuple(p.bbox()) for p in (region & k.Region(window)).each()):
            x, y, u, v = shape
            fill = color or ("#1aa78e" if y > rails[0]["probe"] else "#d48833")
            detail.append(f'<rect x="{x}" y="{-v}" width="{u-x}" height="{v-y}" fill="{fill}"/>')
    detail.append('</svg>')
    label(detail, 31, 82, "vccd1")
    label(detail, 31, 268, "vssd1")
    for rail in rails:
        x = (rail["x"]-1456000)/100 + 20
        detail.append(f'<circle cx="{x}" cy="197" r="5" stroke="white" fill="#10263a" stroke-width="2"/>')
    label(detail, 181, 202, "Probe points")
    label(detail, 22, 369, "44 × 30 µm window   ·   white squares = via4")
    return {"straps.svg": finish(overview), "access.svg": finish(detail)}


def line_case(contacts, central, dual, polarity):
    """Met5 line with four-cut ring feeds and individual two-cut met4 taps.

    Positive polarity reports supply loss. Return currents have the opposite sign.
    Using mA and ohms gives mV directly.
    """
    left, right = sorted(x for x, count in contacts if count == 4)
    xs = sorted(x for x, count in contacts if count == 2)
    require(len(xs) == len(set(xs)) == 112 and left < xs[0] < xs[-1] < right, "unexpected taps")
    active = set(xs[42:70] if central else xs)
    loads = [1/len(active) if x in active else 0 for x in xs]
    # Electrical distance to the left source, in ohms. The left feed supplies
    # each tap in proportion to its resistance to the opposite end.
    distance = [CUT/4 + M5*(x-left)/3100 for x in xs]
    total = CUT/2 + M5*(right-left)/3100
    feed = sum(i*(1-r/total) for i, r in zip(loads, distance)) if dual else 1.
    current, drop, previous = feed, 0., 0.
    taps = []
    for x, r, load in zip(xs, distance, loads):
        drop += (r-previous)*current
        previous = r
        current -= load
        taps.append(dict(x_um=x/1000, load_ma=round(load, 12),
                         loss_mv=round(drop+load*CUT/2, 9),
                         rightward_ma=round(polarity*current, 9)))
    require(abs(drop + (total-previous)*current if dual else current) < 1e-10, "feed balance")

    # Independent nodal reference. Model both tap cuts separately and reduce the ring cuts in parallel.
    lines = ["TT03 met5 distributed load", f"Rleft end0 0 {CUT/4}"]
    for j, (x, load) in enumerate(zip(xs, loads), 1):
        segment = x - (xs[j-2] if j > 1 else left)
        lines.append(f"Rm{j} end{j-1} end{j} {M5*segment/3100}")
        for cut in (1, 2):
            lines.append(f"Rv{j}_{cut} end{j} tap{j} {CUT}")
        lines.append(f"I{j} tap{j} 0 {polarity*load*1e-3}")
    if dual:
        lines.extend([f"Rlast end{len(xs)} ring {M5*(right-xs[-1])/3100}", f"Rright ring 0 {CUT/4}"])
    lines += [".control", "op", "set numdgt=14"]
    lines += [f"print v(tap{i})" for i in range(1, len(xs)+1)]
    lines += ["quit", ".endc", ".end"]
    out = subprocess.check_output(["ngspice", "-b"], input="\n".join(lines)+"\n", text=True)
    ref = re.findall(r"v\(tap(\d+)\)\s*=\s*(\S+)", out)
    require(len(ref) == len(xs), "ngspice did not report every tap")
    for j, voltage in ref:
        require(abs(taps[int(j)-1]["loss_mv"] + polarity*1000*float(voltage)) < 1e-6,
                "tap differs from ngspice by more than 1 nV")
    return taps


def distributed(parsed, rails):
    profiles = {}
    for case, central, dual in [("Distributed", False, True), ("Central", True, True),
                                ("Left feed only", False, False)]:
        profiles[case] = {r["net"]: line_case(parsed[3][r["net"], r["y"]], central, dual, sign)
                          for r, sign in zip(rails, (1, -1))}

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 570 330" font-family="system-ui,sans-serif">',
           '<title>Voltage loss along the vccd1 met5 strap at met4 landings</title>',
           '<rect width="570" height="330" fill="#10263a"/>']
    def label(x, y, text, color="#e1edf6"):
        svg.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="16">{text}</text>')
    label(22, 30, "Supply drop at met4 taps (mV)")
    for mv in range(0, 16, 5):
        y = 265-14*mv
        label(20, y+5, mv)
        svg.append(f'<path d="M50 {y}h493" stroke="#43586b"/>')
    for mm in range(4):
        label(46+mm*162, 286, mm)
    label(195, 317, "Wrapper x (mm)")
    for (name, data), color, pos in zip(profiles.items(), ("#62e3cd","#ffc06b","#d8baff"),
                                         [(259, 244),(251, 163),(236, 82)]):
        points = " ".join(f'{50+t["x_um"]*.162:.2f},{265-14*t["loss_mv"]:.2f}'
                          for t in data["vccd1"])
        svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3"/>')
        label(*pos, name, color)
    return {"profiles.json": json.dumps(profiles, separators=(",", ":"))+"\n",
            "profiles.svg": "\n".join(svg+["</svg>", ""])}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--cache", type=Path, default=Path.home()/".cache"/"tt03-pdn"/REV)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    deffile, gds = [fetch(n, args.cache) for n in HASH]
    parsed = parse(deffile.read_text())
    regions = read_gds(gds)
    verify(parsed, regions)
    negative_control(parsed, regions)
    rails = [sample("vccd1", 1486925, 1854480, parsed, regions[0]),
             sample("vssd1", 1469560, 1835880, parsed, regions[0])]
    summary = dict(revision=REV, sha256=HASH, met5=len(parsed[0]), via4=len(parsed[1]),
                   stripes=Counter(net for net, y in parsed[3]), rails=rails)
    outputs = {"loop.cir": reference(rails), "audit.json": json.dumps(summary, indent=2)+"\n"}
    outputs.update(figures(parsed, regions, rails))
    outputs.update(distributed(parsed, rails))
    for name, data in outputs.items():
        if args.check:
            require((DIR/name).read_text() == data, "stale " + name)
        else:
            (DIR/name).write_text(data)
    print(summary)


if __name__ == "__main__":
    main()
