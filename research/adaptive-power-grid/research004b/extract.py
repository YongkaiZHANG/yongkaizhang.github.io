"""Resistive extraction from GDS rectangles and cuts, independent of routing choices."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations

import klayout.db as kdb
import numpy as np

from research003.solver import Backend, Graph, System
from research004.klayout_check import read_rectangles

from .fixture import CAPACITY_SCALE, LIMIT_V, PINS, PROFILE, VIA_AMP, VIA_OHMS


@dataclass(frozen=True, order=True)
class Node:
    layer: str
    x: int
    y: int


@dataclass(frozen=True)
class Branch:
    a: Node
    b: Node
    ohms: Fraction
    capacity_a: Fraction
    layer: str


@dataclass(frozen=True)
class Circuit:
    nodes: tuple[Node, ...]
    branches: tuple[Branch, ...]
    ports: dict[str, Node]


def center_rect(box):
    if (box.left + box.right) % 2 or (box.bottom + box.top) % 2:
        raise ValueError("Contact center must be representable in integer DBU")
    return box.center()


def merged_rectangles(regions):
    strips = defaultdict(list)
    for layer in PROFILE.data["layers"]:
        for polygon in regions[layer].merged().each():
            if not polygon.is_box():
                raise ValueError("Extractor supports uniform rectangular strips")
            strips[layer].append(polygon.bbox())
    return strips


def topology_reference(regions, ports):
    """Use KLayout's netlist engine independently of the resistor segmentation."""
    extractor = kdb.LayoutToNetlist("TILED_PDN", float(PROFILE.dbu_nm / 1000))
    for layer, region in regions.items():
        extractor.register(region, layer)
        extractor.connect(region)
    for via, rule in PROFILE.data["vias"].items():
        for layer in rule["layers"]:
            extractor.connect(regions[layer], regions[via])
    extractor.extract_netlist()
    result = {}
    for name, node in ports.items():
        net = extractor.probe_net(regions[node.layer], kdb.Point(node.x, node.y))
        if net is None:
            raise ValueError(f"KLayout found no physical contact at {name}")
        result[name] = net.cluster_id
    return result


def extract(path, manifest, pins=PINS):
    _, groups = read_rectangles(path, manifest, PROFILE)
    regions = {layer: kdb.Region() for layer in (*PROFILE.data["layers"], *PROFILE.data["vias"])}
    for entry, boxes in groups:
        if entry["type"] in ("metal", "via"):
            regions[entry["layer"]] += kdb.Region(boxes)
    strips = merged_rectangles(regions)
    contacts = defaultdict(set)
    branches = []

    def attach(layer, box):
        center = center_rect(box)
        x, y = center.x, center.y
        for stripe_index, stripe in enumerate(strips[layer]):
            if (stripe.left <= box.left < box.right <= stripe.right
                    and stripe.bottom <= box.bottom < box.top <= stripe.top):
                if y != stripe.center().y:
                    raise ValueError("Only centered terminal and cut contacts are modeled")
                node = Node(layer, x, y)
                contacts[layer, stripe_index].add(node)
                return node
        raise ValueError(f"Open contact on {layer} at ({x}, {y})")

    ports = {pin.name: attach(pin.layer, kdb.Box(pin.box.x0, pin.box.y0, pin.box.x1, pin.box.y1)) for pin in pins}
    if len(ports) != len(pins) or len(set(ports.values())) != len(ports):
        raise ValueError("Ambiguous physical terminals")

    for entry, boxes in groups:
        if entry["type"] != "via":
            continue
        via = entry["layer"]
        for b in boxes:
            lower, upper = [attach(layer, b) for layer in PROFILE.data["vias"][via]["layers"]]
            branches.append(Branch(lower, upper, VIA_OHMS, VIA_AMP, via))

    for layer, stripe_boxes in strips.items():
        for index, box in enumerate(stripe_boxes):
            nodes = sorted(contacts[layer, index])
            if not nodes:
                raise ValueError("Metal component has no terminal or cut attachment")
            rsheet = Fraction(PROFILE.rule(layer, "sheet_resistance_ohms"))
            capacity = Fraction(PROFILE.rule(layer, "metal_current_a_per_dbu")) * box.height()
            for a, b in zip(nodes, nodes[1:]):
                branches.append(Branch(a, b, rsheet * (b.x - a.x) / box.height(), capacity, layer))
    circuit = Circuit(tuple(sorted(set(ports.values()) | {n for b in branches for n in (b.a, b.b)})),
                      tuple(sorted(branches, key=lambda b: (b.a, b.b))), ports)
    validate_connectivity(circuit, topology_reference(regions, ports))
    return circuit


def validate_connectivity(circuit, reference):
    adjacent = defaultdict(set)
    for b in circuit.branches:
        adjacent[b.a].add(b.b)
        adjacent[b.b].add(b.a)
    components = {}
    for node in circuit.nodes:
        if node in components:
            continue
        stack = [node]
        for vertex in stack:
            if vertex in components:
                continue
            components[vertex] = node
            stack.extend(adjacent[vertex])
    for (a, pa), (b, pb) in combinations(circuit.ports.items(), 2):
        connected = components[pa] == components[pb]
        if connected != (reference[a] == reference[b]):
            raise ValueError("Resistive extraction and independent KLayout connectivity disagree")
        if connected != (a.split(".")[1] == b.split(".")[1]):
            raise ValueError("Physical rail open or short")
    grounded = {components[node] for name, node in circuit.ports.items() if name.startswith("source.")}
    if not set(components.values()) <= grounded:
        raise ValueError("Floating extracted resistor component")


def build_system(circuit, loads):
    """Stamp source boundary and signed workload columns on the extracted node graph."""
    ids = {node: i for i, node in enumerate(circuit.nodes)}
    loads = tuple(loads)
    injections = np.zeros((len(ids), len(loads)))
    injections[ids[circuit.ports["load.VDD"]]] = -np.asarray(loads, dtype=float)
    injections[ids[circuit.ports["load.VSS"]]] = np.asarray(loads, dtype=float)
    source = ((ids[circuit.ports["source.VDD"]], (1.,) * len(loads)),
              (ids[circuit.ports["source.VSS"]], (0.,) * len(loads)))
    graph = Graph(tuple((ids[b.a], ids[b.b]) for b in circuit.branches), tuple(injections), source)
    return System(graph), [float(1 / b.ohms) for b in circuit.branches]


def solve(circuit, loads, method="cholmod_fresh"):
    system, g = build_system(circuit, loads)
    state = Backend(system, method).propose(g)
    ids = {node: i for i, node in enumerate(circuit.nodes)}
    v = state.voltage[ids[circuit.ports["load.VDD"]]] - state.voltage[ids[circuit.ports["load.VSS"]]]
    capacity = np.asarray([float(b.capacity_a * CAPACITY_SCALE) for b in circuit.branches])
    utilization = np.max(np.abs(state.current) / capacity[:, None], axis=0)
    return state, v, utilization


def cut_capacity(circuit, rail):
    """Exact minimum source/load cut capacity of the extracted tiny rail."""
    source = circuit.ports[f"source.{rail}"]
    target = circuit.ports[f"load.{rail}"]
    active = {source}
    while True:
        expanded = active | {n for b in circuit.branches if b.a in active or b.b in active for n in (b.a, b.b)}
        if expanded == active:
            break
        active = expanded
    if target not in active:
        return Fraction(0)
    branches = [b for b in circuit.branches if b.a in active]
    middle = sorted(active - {source, target})
    return min(sum(b.capacity_a for b in branches if (b.a in cut) != (b.b in cut)) * CAPACITY_SCALE
               for size in range(len(middle) + 1) for group in combinations(middle, size)
               for cut in [{source, *group}])


def pass_limits(voltage, ratio):
    return min(voltage) >= float(LIMIT_V) - 1e-10 and max(ratio) <= 1 + 1e-10
