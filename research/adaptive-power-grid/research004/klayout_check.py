"""Read back GDS and check the declared subset using KLayout regions."""

from collections import defaultdict
from fractions import Fraction
from itertools import combinations

import klayout.db as kdb


VERSION = kdb.__version__


def _box(b):
    return kdb.Box(b.x0, b.y0, b.x1, b.y1)


def export_gds(path, profile, boundary, metals, vias=(), obstacles=()):
    layout = kdb.Layout()
    layout.dbu = float(profile.dbu_nm / 1000)
    top = layout.create_cell("PDN_RESEARCH004")
    manifest = [{"gds": [100, 0], "type": "boundary"}]
    top.shapes(layout.layer(100, 0)).insert(_box(boundary))
    groups = defaultdict(list)
    for metal in metals:
        groups[("metal", metal.layer, metal.net)].append(metal.box)
    for obstacle in obstacles:
        groups[("obstacle", obstacle.layer, obstacle.net)].append(obstacle.box)
    for index, via in enumerate(vias):
        groups[("via", via.kind, via.net, index, via.columns, via.rows)].extend(via.cuts(profile))
    for datatype, (key, boxes) in enumerate(sorted(groups.items()), 1):
        role, layer, net, *array = key
        layer_no = profile.via(layer, "cut_gds")[0] if role == "via" else profile.rule(layer, "gds")[0]
        if role == "obstacle":
            layer_no += 10
        top_layer = top.shapes(layout.layer(layer_no, datatype))
        for box in boxes:
            top_layer.insert(_box(box))
        manifest.append({"gds": [layer_no, datatype], "type": role, "layer": layer, "net": net, "array": array})
    options = kdb.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    layout.write(str(path), options)
    return manifest


def _close(a, b, distance):
    # Integer distances strictly below the rule include interaction at distance d-1.
    return not kdb.Region(a).sized(distance - 1).interacting(kdb.Region(b)).is_empty()


def inspect(path, manifest, profile):
    layout = kdb.Layout()
    layout.read(str(path))
    if abs(layout.dbu - float(profile.dbu_nm / 1000)) > 1e-12:
        raise ValueError("Unexpected GDS database unit")
    top = layout.top_cell()
    region_by_net = {}
    blocks = []
    cuts = []
    boundary = None
    errors = set()
    for entry in manifest:
        index = layout.find_layer(*entry["gds"])
        if index is None:
            raise ValueError(f"GDS layer absent {entry['gds']}")
        region = kdb.Region(top.begin_shapes_rec(index))
        role = entry["type"]
        if role == "boundary":
            boundary = region.bbox()
            continue
        if role == "metal":
            region_by_net[entry["layer"], entry["net"]] = region
        if role == "obstacle":
            blocks.extend((entry["layer"], polygon.bbox()) for polygon in region.each())
        if role == "via":
            if any(not polygon.is_box() for polygon in region.each()):
                errors.add("via_cut")
            cuts.append((entry, [polygon.bbox() for polygon in region.each()]))
    if boundary is None:
        raise ValueError("GDS boundary layer missing")

    area = 0
    metal = []
    for (layer, net), region in region_by_net.items():
        area += region.area()
        for polygon in region.merged().each():
            if not polygon.is_box():
                errors.add("nonrectangular_scope")
                continue
            b = polygon.bbox()
            metal.append((layer, net, b))
            width = b.height()
            for rule, lower in (("min_width_dbu", True), ("hard_max_dbu", False),
                                ("unslotted_max_dbu", False), ("design_budget_dbu", False),
                                ("min_area_dbu2", True)):
                value = profile.rule(layer, rule)
                measurement = b.area() if rule == "min_area_dbu2" else width
                if value is not None and (measurement < value if lower else measurement > value):
                    errors.add("min_width" if rule == "min_width_dbu" else
                               "min_area" if rule == "min_area_dbu2" else rule)

    def legal_gap(layer, a, b):
        overlap = min(a.right, b.right) - max(a.left, b.left)
        rule = profile.rule(layer, "base_spacing_dbu")
        if overlap > 0:
            for w, length, gap in profile.rule(layer, "wide_spacing_dbu"):
                extent = (a.width(), b.width()) if profile.data["id"].startswith("freepdk45") else (overlap, overlap)
                if (a.height() > w and extent[0] > length) or (b.height() > w and extent[1] > length):
                    rule = max(rule, gap)
        return not _close(a, b, rule)

    for (layer, net, a), (other_layer, other_net, b) in combinations(metal, 2):
        if layer != other_layer:
            continue
        if net != other_net and a.touches(b):
            errors.add("short")
        elif not legal_gap(layer, a, b):
            errors.add("spacing")
    for layer, _, box in metal:
        if any(other_layer == layer and not legal_gap(layer, box, b) for other_layer, b in blocks):
            errors.add("obstacle_clearance")
    flat_cuts = []
    for entry, boxes in cuts:
        via = entry["layer"]
        _, columns, rows = entry["array"]
        if [columns, rows] not in profile.via(via, "array_shapes"):
            errors.add("via_array")
            continue
        cut_size = profile.via(via, "cut_size_dbu")
        if not boxes:
            errors.add("via_cut")
            continue
        if any(b.width() != cut_size or b.height() != cut_size for b in boxes):
            errors.add("via_cut")
        landing = kdb.Region(boxes).bbox()
        pitch = cut_size + profile.via(via, "cut_spacing_dbu")
        expected = {(landing.left + i*pitch, landing.bottom + j*pitch)
                    for i in range(columns) for j in range(rows)}
        if len(boxes) != len(expected) or {(b.left, b.bottom) for b in boxes} != expected:
            errors.add("via_configuration")
        flat_cuts.extend((via, b) for b in boxes)
        for layer, margin in zip(profile.data["vias"][via]["layers"], profile.via(via, "enclosure_dbu"), strict=True):
            along_x = kdb.Box(landing.left-margin, landing.bottom, landing.right+margin, landing.top)
            along_y = kdb.Box(landing.left, landing.bottom-margin, landing.right, landing.top+margin)
            region = region_by_net.get((layer, entry["net"]), kdb.Region())
            if not any((kdb.Region(b) - region).is_empty() for b in (along_x, along_y)):
                errors.add("via_enclosure")
    for (kind, a), (other_kind, b) in combinations(flat_cuts, 2):
        if other_kind == kind and _close(a, b, profile.via(kind, "cut_spacing_dbu")):
            errors.add("via_spacing")
    for box in ([p.bbox() for region in region_by_net.values() for p in region.each()]
                + [b for _, b in blocks] + [b for _, b in flat_cuts]):
        if any(v % profile.grid for v in (box.left, box.bottom, box.right, box.top)):
            errors.add("grid")
        if not (kdb.Region(box) - kdb.Region(boundary)).is_empty():
            errors.add("corridor")

    densities = {}
    if not errors:
        for layer in profile.data["layers"]:
            rule = profile.rule(layer, "density")
            if rule is None:
                continue
            width, height = rule["window_dbu"]
            region = kdb.Region()
            for (name, _), source in region_by_net.items():
                if name == layer:
                    region += source
            # Exhaust all grid-aligned vertical origins. Along X, rectangle
            # clipping is piecewise linear, so scan its breakpoints plus bounds.
            edges = {v for polygon in region.merged().each() for v in (polygon.bbox().left, polygon.bbox().right)}
            last_x = boundary.right - width
            xs = {boundary.left, last_x} | {x for e in edges for x in (e - width, e)
                                           if boundary.left <= x <= last_x}
            peak = max((region & kdb.Region(kdb.Box(x, y, x + width, y + height))).area()
                       for x in xs for y in range(boundary.bottom, boundary.top - height + 1, profile.grid))
            densities[layer] = Fraction(peak, width*height)
            if densities[layer] > Fraction(rule["max_fraction"]):
                errors.add("density")
    return {"violations": sorted(errors), "union_area_dbu2": area, "peak_density": densities}
