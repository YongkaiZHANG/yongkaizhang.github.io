"""Finite Manhattan research catalog in integer database units."""

from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path


ROOT = Path(__file__).parent
PROFILE_IDS = ("explicit-caps-v1", "freepdk45-r173-rectangles-v1")
STATUS = {"implemented", "research_assumption", "unavailable", "explicitly_absent"}


@dataclass(frozen=True)
class TechnologyProfile:
    data: dict
    digest: str

    @classmethod
    def load(cls, profile_id):
        if profile_id not in PROFILE_IDS:
            raise ValueError(f"Unknown technology profile {profile_id}")
        content = (ROOT / f"{profile_id}.json").read_bytes()
        data = json.loads(content)
        if data["schema_version"] != 1 or data["id"] != profile_id:
            raise ValueError("Unsupported profile identity or schema")
        if data["scope"] != "parallel_rectangles_only":
            raise ValueError("Unsupported geometry scope")
        profile = cls(data, sha256(content).hexdigest())
        if profile.grid <= 0 or profile.dbu_nm <= 0:
            raise ValueError("Invalid database units or manufacturing grid")
        for layer in data["layers"]:
            rules = data["layers"][layer]
            if profile.rule(layer, "routing_direction") != "horizontal":
                raise ValueError("Only horizontal layers are supported")
            if not (0 <= profile.rule(layer, "track_phase_dbu") < profile.rule(layer, "track_pitch_dbu")):
                raise ValueError("Invalid track lattice")
            for key, rule in rules.items():
                if key != "lpp":
                    profile.value(rule)
        return profile

    @staticmethod
    def value(rule):
        status, value = rule["status"], rule["value"]
        if status not in STATUS or (value is None) != (status in {"unavailable", "explicitly_absent"}):
            raise ValueError("Invalid rule status/value combination")
        return value

    @property
    def grid(self):
        return self.value(self.data["manufacturing_grid_dbu"])

    @property
    def dbu_nm(self):
        return Fraction(self.data["dbu_nm"])

    def rule(self, layer, name):
        return self.value(self.data["layers"][layer][name])

    def via(self, kind, name):
        return self.value(self.data["vias"][kind][name])

    def width_errors(self, layer, width):
        errors = set()
        if width < self.rule(layer, "min_width_dbu"):
            errors.add("min_width")
        for key in ("hard_max_dbu", "unslotted_max_dbu", "design_budget_dbu"):
            limit = self.rule(layer, key)
            if limit is not None and width > limit:
                errors.add(key)
        return errors

    def widths(self, layer):
        return [w for w in self.rule(layer, "width_catalog_dbu") if not self.width_errors(layer, w)]

    def spacing(self, layer, width, length, overlap):
        # The synthetic and public fixtures both use strict thresholds.
        candidates = [self.rule(layer, "base_spacing_dbu")]
        for threshold, min_length, distance in self.rule(layer, "wide_spacing_dbu"):
            effective_length = length if self.data["id"].startswith("freepdk45") else overlap
            if overlap > 0 and width > threshold and effective_length > min_length:
                candidates.append(distance)
        return max(candidates)


@dataclass(frozen=True, order=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    def __post_init__(self):
        if self.x0 >= self.x1 or self.y0 >= self.y1:
            raise ValueError("Boxes must have positive area")

    @property
    def length(self):
        return self.x1 - self.x0

    @property
    def width(self):
        return self.y1 - self.y0

    @property
    def area(self):
        return self.length * self.width

    def gaps(self, other):
        return max(self.x0 - other.x1, other.x0 - self.x1), max(self.y0 - other.y1, other.y0 - self.y1)

    def contains(self, other, x_margin=0, y_margin=0):
        return (self.x0 + x_margin <= other.x0 <= other.x1 <= self.x1 - x_margin
                and self.y0 + y_margin <= other.y0 <= other.y1 <= self.y1 - y_margin)


def clipped_area(a, b):
    return (max(0, min(a.x1, b.x1) - max(a.x0, b.x0))
            * max(0, min(a.y1, b.y1) - max(a.y0, b.y0)))


def cover(boxes):
    return Box(min(b.x0 for b in boxes), min(b.y0 for b in boxes),
               max(b.x1 for b in boxes), max(b.y1 for b in boxes))


def components(boxes):
    """Connected same-net boxes, including touching edges and corners."""
    pending = set(boxes)
    while pending:
        group = [pending.pop()]
        for box in group:
            adjoining = {other for other in pending if max(box.gaps(other)) <= 0}
            pending -= adjoining
            group.extend(sorted(adjoining))
        yield group


def union_area(boxes):
    x = sorted({v for b in boxes for v in (b.x0, b.x1)})
    area = 0
    for left, right in zip(x, x[1:]):
        runs = sorted((b.y0, b.y1) for b in boxes if b.x0 <= left < b.x1)
        end = runs[0][0] if runs else 0
        for low, high in runs:
            area += (right - left) * max(0, high - max(end, low))
            end = max(end, high)
    return area


@dataclass(frozen=True)
class Metal:
    net: str
    layer: str
    box: Box


@dataclass(frozen=True)
class ViaArray:
    net: str
    kind: str
    x: int
    y: int
    columns: int
    rows: int

    def cuts(self, profile):
        size = profile.via(self.kind, "cut_size_dbu")
        pitch = size + profile.via(self.kind, "cut_spacing_dbu")
        return tuple(Box(self.x + i*pitch, self.y + j*pitch, self.x + i*pitch + size, self.y + j*pitch + size)
                     for i in range(self.columns) for j in range(self.rows))


def pair_error(profile, a, b):
    dx, dy = a.box.gaps(b.box)
    if a.net != b.net and max(dx, dy) <= 0:
        return "short"
    overlap = max(0, min(a.box.x1, b.box.x1) - max(a.box.x0, b.box.x0))
    distance = max(profile.spacing(a.layer, wire.box.width, wire.box.length, overlap) for wire in (a, b))
    return "spacing" if max(dx, dy) < distance else None


def peak_density(boxes, boundary, width, height):
    if width > boundary.length or height > boundary.width:
        raise ValueError("Density window must fit inside the verification region")

    def origins(low, high, size, edges):
        return {low, high - size} | {x for e in edges for x in (e, e - size) if low <= x <= high - size}

    xs = origins(boundary.x0, boundary.x1, width, (x for b in boxes for x in (b.x0, b.x1)))
    ys = origins(boundary.y0, boundary.y1, height, (y for b in boxes for y in (b.y0, b.y1)))
    best = max(sum(clipped_area(b, Box(x, y, x + width, y + height)) for b in boxes)
               for x in xs for y in ys)
    return Fraction(best, width * height)


def verify(profile, boundary, metals, vias=(), obstacles=()):
    """Verify whole polygons and return exact metrics for the declared subset."""
    errors = set()
    merged = []
    total_area = 0
    for layer in profile.data["layers"]:
        for net in sorted({m.net for m in metals if m.layer == layer}):
            for group in components(m.box for m in metals if m.layer == layer and m.net == net):
                bbox = cover(group)
                area = union_area(group)
                if area != bbox.area:
                    errors.add("nonrectangular_scope")
                    continue
                total_area += area
                merged.append(Metal(net, layer, bbox))
                errors.update(profile.width_errors(layer, bbox.width))
                min_area = profile.rule(layer, "min_area_dbu2")
                if min_area is not None and area < min_area:
                    errors.add("min_area")

    cut_shapes = []
    for via in vias:
        if [via.columns, via.rows] not in profile.via(via.kind, "array_shapes"):
            errors.add("via_array")
            continue
        cuts = via.cuts(profile)
        cut_shapes.extend((via.kind, cut) for cut in cuts)
        landing = cover(cuts)
        enclosures = profile.via(via.kind, "enclosure_dbu")
        for layer, margin in zip(profile.data["vias"][via.kind]["layers"], enclosures, strict=True):
            if not any(m.layer == layer and m.net == via.net and
                       (m.box.contains(landing, x_margin=margin) or m.box.contains(landing, y_margin=margin))
                       for m in merged):
                errors.add("via_enclosure")

    for m in (*metals, *obstacles):
        if m.layer not in profile.data["layers"]:
            errors.add("unknown_layer")
    for box in [m.box for m in (*metals, *obstacles)] + [box for _, box in cut_shapes]:
        if any(value % profile.grid for value in (box.x0, box.x1, box.y0, box.y1)):
            errors.add("grid")
        if not boundary.contains(box):
            errors.add("corridor")
    for a, b in combinations(merged, 2):
        if a.layer == b.layer and (error := pair_error(profile, a, b)):
            errors.add(error)
    for a in merged:
        for obstacle in obstacles:
            if a.layer == obstacle.layer and pair_error(profile, a, obstacle):
                errors.add("obstacle_clearance")
    for (kind, a), (other_kind, b) in combinations(cut_shapes, 2):
        if kind == other_kind and max(a.gaps(b)) < profile.via(kind, "cut_spacing_dbu"):
            errors.add("via_spacing")

    densities = {}
    if not errors:
        for layer in profile.data["layers"]:
            rule = profile.rule(layer, "density")
            if rule is not None:
                boxes = [m.box for m in merged if m.layer == layer]
                peak = peak_density(boxes, boundary, *rule["window_dbu"])
                densities[layer] = peak
                if peak > Fraction(rule["max_fraction"]):
                    errors.add("density")
    return {"violations": sorted(errors), "union_area_dbu2": total_area, "peak_density": densities}
