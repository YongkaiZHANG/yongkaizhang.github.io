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


def read_rectangles(path, manifest, profile):
    """Read the flat GDS contract without silently converting or dropping shapes."""
    layout = kdb.Layout()
    layout.read(str(path))
    if abs(layout.dbu - float(profile.dbu_nm / 1000)) > 1e-12:
        raise ValueError("Unexpected GDS database unit")
    roots = list(layout.top_cells())
    if len(roots) != 1 or any(roots[0].each_inst()):
        raise ValueError("Expected one flat GDS top cell")
    top = roots[0]
    mapped = {}
    groups = set()
    for entry in manifest:
        number = entry.get("gds")
        if (not isinstance(number, (list, tuple)) or len(number) != 2
                or any(type(value) is not int or not 0 <= value <= 65535 for value in number)):
            raise ValueError("Invalid manifest GDS layer/datatype")
        number = tuple(number)
        if number in mapped:
            raise ValueError("Duplicate manifest GDS layer/datatype")

        role, layer, net = entry.get("type"), entry.get("layer"), entry.get("net")
        if role == "boundary":
            group = ("boundary",)
            expected_layer = 100
            if number[1] != 0:
                raise ValueError("Invalid GDS boundary mapping")
        elif role in {"metal", "obstacle", "via"} and isinstance(net, str) and net:
            if role == "via" and layer in profile.data["vias"]:
                array = entry.get("array")
                if (not isinstance(array, (list, tuple)) or len(array) != 3
                        or any(type(value) is not int or value < 0 for value in array)):
                    raise ValueError("Invalid manifest via array")
                group = (role, array[0])
                expected_layer = profile.via(layer, "cut_gds")[0]
            elif role in {"metal", "obstacle"} and layer in profile.data["layers"]:
                group = (role, layer, net)
                expected_layer = profile.rule(layer, "gds")[0] + (10 if role == "obstacle" else 0)
            else:
                raise ValueError("Unknown manifest technology layer")
        else:
            raise ValueError("Unknown or incomplete manifest geometry role")
        if number[0] != expected_layer:
            raise ValueError("Manifest conflicts with technology layer mapping")
        if group in groups:
            raise ValueError("Duplicate manifest geometry group")
        groups.add(group)
        mapped[number] = entry

    geometry = {}
    for index in layout.layer_indexes():
        shapes = top.shapes(index)
        if shapes.is_empty():
            continue
        info = layout.get_info(index)
        number = (info.layer, info.datatype)
        if number not in mapped:
            raise ValueError(f"Unmapped populated GDS layer/datatype {number}")
        boxes = []
        for shape in shapes.each():
            if shape.is_box():
                box = shape.box
            elif shape.is_polygon() and shape.polygon.is_box():
                box = shape.polygon.bbox()
            else:
                raise ValueError(f"Unsupported GDS shape on {number}")
            if box.area() <= 0:
                raise ValueError(f"Non-positive GDS rectangle on {number}")
            boxes.append(box)
        geometry[number] = boxes
    if missing := mapped.keys() - geometry.keys():
        raise ValueError(f"Manifest GDS layer absent or empty {sorted(missing)}")
    if len(geometry.get((100, 0), ())) != 1:
        raise ValueError("Expected exactly one GDS boundary rectangle")
    boundary = geometry.pop((100, 0))[0]
    if any(v % profile.grid for v in (boundary.left, boundary.bottom, boundary.right, boundary.top)):
        raise ValueError("GDS boundary is off the manufacturing grid")
    return boundary, [(mapped[number], boxes) for number, boxes in geometry.items()]


def inspect(path, manifest, profile):
    boundary, geometry = read_rectangles(path, manifest, profile)
    region_by_net = {}
    blocks = []
    cuts = []
    errors = set()
    for entry, boxes in geometry:
        role = entry["type"]
        if role == "metal":
            region_by_net[entry["layer"], entry["net"]] = kdb.Region(boxes)
        elif role == "obstacle":
            blocks.extend((entry["layer"], box) for box in boxes)
        else:
            cuts.append((entry, boxes))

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
            if width > boundary.width() or height > boundary.height():
                raise ValueError("Density window does not fit the GDS boundary")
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
