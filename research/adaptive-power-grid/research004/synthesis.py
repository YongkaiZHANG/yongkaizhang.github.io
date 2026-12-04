"""Exhaustive paired-rail sizing on one finite geometry catalog per fixture."""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations, product
from time import perf_counter

from .catalog import Box, Metal, TechnologyProfile, verify


@dataclass(frozen=True)
class Track:
    layer: str
    y: int
    eligible_nets: tuple[str, ...]


@dataclass(frozen=True)
class Fixture:
    name: str
    profile_id: str
    boundary: Box
    tile_width: int
    tracks: tuple[Track, ...]
    # Workloads provide one nonnegative load current in mA per domain.
    workloads_ma: dict[str, tuple[int, ...]]
    domains: tuple[str, ...] = ("D0",)
    obstacles: tuple[Metal, ...] = ()


@dataclass(frozen=True)
class Strap:
    track: Track
    net: str
    width: int

    def shape(self, boundary):
        low = self.track.y - self.width // 2
        return Metal(self.net, self.track.layer, Box(boundary.x0, low, boundary.x1, low + self.width))


def fixtures():
    basic = ("D0.VDD", "D0.VSS")
    shared = ("D0.VDD", "D1.VDD")
    shared_return = ("D0.VSS", "D1.VSS")

    def track(y, nets, layer="M1"):
        return Track(layer, y, nets)

    two_rails = tuple(track(y, (net,)) for net, rows in zip(basic, ((12, 36), (84, 108)), strict=True)
                      for y in rows)
    # The obstacle is local to the second D0.VDD track and spans a tile seam.
    obstacle = Metal("keepout", "M1", Box(180, 51, 260, 57))
    return (
        Fixture("parallel-recovery", "explicit-caps-v1", Box(0, 0, 400, 120), 200,
                two_rails, {"nominal": (10,), "peak": (12,)}),
        Fixture("finite-catalog-infeasible", "explicit-caps-v1", Box(0, 0, 400, 120), 200,
                two_rails, {"nominal": (10,), "peak": (18,)}),
        Fixture("narrow-corridor", "explicit-caps-v1", Box(0, 0, 400, 120), 200,
                two_rails, {"nominal": (8,), "peak": (11,)}, obstacles=(obstacle,)),
        Fixture("competing-domains", "explicit-caps-v1", Box(0, 0, 400, 144), 200,
                (track(12, ("D0.VDD",)), track(36, shared), track(60, ("D1.VDD",)),
                 track(84, ("D0.VSS",)), track(108, shared_return), track(132, ("D1.VSS",))),
                {"D0-peak": (12, 6), "D1-peak": (6, 12), "simultaneous": (12, 12)},
                domains=("D0", "D1")),
        Fixture("freepdk45-rectangles", "freepdk45-r173-rectangles-v1", Box(0, 0, 480, 384), 240,
                (track(32, ("D0.VDD",)), track(160, ("D0.VDD",)),
                 track(224, ("D0.VSS",), "M2"), track(352, ("D0.VSS",), "M2")),
                {"nominal": (12,), "peak": (16,)}),
    )


def fragments(straps, fixture):
    """Split ownership at integer tile seams. Fragments cover each stripe exactly once."""
    for strap in straps:
        metal = strap.shape(fixture.boundary)
        b = metal.box
        for start in range(b.x0, b.x1, fixture.tile_width):
            yield Metal(metal.net, metal.layer, Box(start, b.y0, min(start + fixture.tile_width, b.x1), b.y1))


def legal_options(profile, fixture, track):
    pitch = profile.rule(track.layer, "track_pitch_dbu")
    phase = profile.rule(track.layer, "track_phase_dbu")
    if (track.y - phase) % pitch:
        raise ValueError(f"{track} is off the configured track lattice")
    return [Strap(track, net, width)
            for net in track.eligible_nets for width in profile.widths(track.layer)
            if not verify(profile, fixture.boundary, [Strap(track, net, width).shape(fixture.boundary)],
                          obstacles=fixture.obstacles)["violations"]]


MIN_VOLTAGE = Fraction("0.94")


def electrical(profile, fixture, straps):
    """Exact parallel-resistor DC model with ideal shared terminals and independent domains."""
    branches = {}
    factors = {}
    voltages = {}
    ratios = {}
    for strap in straps:
        conductance = Fraction(strap.width, fixture.boundary.length) / Fraction(
            profile.rule(strap.track.layer, "sheet_resistance_ohms"))
        branches.setdefault(strap.net, []).append((strap, conductance))
    for domain in fixture.domains:
        supply = branches.get(f"{domain}.VDD")
        return_ = branches.get(f"{domain}.VSS")
        if not supply or not return_:
            return None
        sums = tuple(sum(g for _, g in rail) for rail in (supply, return_))
        factors[domain] = (sums, supply, return_)
    for scenario, demands in fixture.workloads_ma.items():
        voltages[scenario] = {}
        ratios[scenario] = {}
        for domain, demand in zip(fixture.domains, demands, strict=True):
            current = Fraction(demand, 1000)
            sums, supply, return_ = factors[domain]
            drop, lift = [current / g for g in sums]
            voltages[scenario][domain] = {"vdd_v": 1 - drop, "vss_v": lift, "delivered_v": 1 - drop - lift}
            for rail, total in zip((supply, return_), sums, strict=True):
                for strap, conductance in rail:
                    capacity = strap.width * Fraction(profile.rule(strap.track.layer, "metal_current_a_per_dbu"))
                    signed = 1 if strap.net.endswith(".VDD") else -1
                    ratios[scenario][f"{strap.net}/{strap.track.layer}/{strap.track.y}"] = {
                        "signed_a": signed * current * conductance / total,
                        "utilization": current * conductance / total / capacity,
                    }
    min_v = min(v["delivered_v"] for row in voltages.values() for v in row.values())
    max_ratio = max(v["utilization"] for row in ratios.values() for v in row.values())
    return {"voltages": voltages, "currents": ratios, "worst_margin_v": min_v - MIN_VOLTAGE,
            "peak_current_utilization": max_ratio, "feasible": min_v >= MIN_VOLTAGE and max_ratio <= 1}


def capacity_bound(profile, fixture, options):
    """Optimistic per-rail cut. Ignore cross-rail conflicts, never use it to certify feasibility."""
    result = {}
    for domain in fixture.domains:
        for rail in ("VDD", "VSS"):
            net = f"{domain}.{rail}"
            result[net] = sum(max((s.width * Fraction(profile.rule(s.track.layer, "metal_current_a_per_dbu"))
                                   for s in group if s.net == net), default=0) for group in options) * 1000
    return result


def selection(profile, fixture, options, candidate):
    cost, straps, geometry, operating = candidate
    saturated = [s for s in straps if s.width == max(o.width for group in options for o in group
                                                     if o.track == s.track and o.net == s.net)]
    boxes = tuple(s.shape(fixture.boundary) for s in straps)
    y_span = max(m.box.y1 for m in boxes) - min(m.box.y0 for m in boxes)
    return {
        "assignment": straps, "union_area_um2": cost * (profile.dbu_nm / 1000)**2,
        "tracks_used": len(straps), "vias": 0, "local_width_saturated_tracks": len(saturated),
        "used_corridor_span_um": y_span * profile.dbu_nm / 1000,
        "fixture_corridor_um": fixture.boundary.width * profile.dbu_nm / 1000,
        "peak_density": geometry["peak_density"], **operating,
    }


def synthesize(fixture, guardbands=()):
    profile = TechnologyProfile.load(fixture.profile_id)
    if len({(t.layer, t.y) for t in fixture.tracks}) != len(fixture.tracks):
        raise ValueError("Each physical track must appear once")
    if fixture.tile_width <= 0 or fixture.tile_width % profile.grid:
        raise ValueError("Tile seams must be on the manufacturing grid")
    start = perf_counter()
    options = [legal_options(profile, fixture, t) for t in fixture.tracks]
    best = [None, None]
    sensitivity = {g: {"count": 0, "best": None} for g in guardbands}
    counters = dict.fromkeys(("enumerated", "geometry_legal", "connected", "robust_feasible"), 0)
    counts, width_counts = counters.copy(), counters.copy()
    for assignment in product(*([None, *group] for group in options)):
        straps = tuple(s for s in assignment if s is not None)
        width_only = all(n <= 1 for n in Counter(s.net for s in straps).values())
        counts["enumerated"] += 1
        width_counts["enumerated"] += width_only
        shapes = tuple(s.shape(fixture.boundary) for s in straps)
        # Touching branches would share distributed metal and invalidate the
        # independent parallel-resistor model even if their union were legal.
        if any(a.layer == b.layer and a.net == b.net and max(a.box.gaps(b.box)) <= 0
               for a, b in combinations(shapes, 2)):
            continue
        geometry = verify(profile, fixture.boundary, shapes, obstacles=fixture.obstacles)
        if geometry["violations"]:
            continue
        counts["geometry_legal"] += 1
        width_counts["geometry_legal"] += width_only
        operating = electrical(profile, fixture, straps)
        if operating is None:
            continue
        counts["connected"] += 1
        width_counts["connected"] += width_only
        if not operating["feasible"]:
            continue
        counts["robust_feasible"] += 1
        width_counts["robust_feasible"] += width_only
        area = geometry["union_area_dbu2"]
        for guardband, row in sensitivity.items():
            if operating["peak_current_utilization"] <= 1 - guardband:
                row["count"] += 1
                if row["best"] is None or area < row["best"][0]:
                    row["best"] = (area, straps, geometry, operating)
        for i in ([0, 1] if width_only else [1]):
            if best[i] is None or area < best[i][0]:
                best[i] = (area, straps, geometry, operating)
    winners = [selection(profile, fixture, options, item) if item else None for item in best]
    for row in (counts, width_counts):
        row["robust_feasible_fraction_of_connected"] = Fraction(row["robust_feasible"], row["connected"]) if row["connected"] else None
    result = {
        "profile": profile.data["id"], "profile_sha256": profile.digest,
        "local_catalog": [[(s.net, s.width) for s in group] for group in options],
        "rail_cut_upper_ma": capacity_bound(profile, fixture, options),
        "width_only": {"counts": dict(width_counts), "winner": winners[0]},
        "topology": {"counts": dict(counts), "winner": winners[1]},
    }
    if sensitivity:
        nominal = winners[1]
        rows = []
        for g, row in sensitivity.items():
            selected = selection(profile, fixture, options, row["best"]) if row["best"] else None
            rows.append({
                "capacity_derating": g,
                "nominal_layout_passes": nominal["peak_current_utilization"] <= 1 - g if nominal else None,
                "nominal_derated_utilization": nominal["peak_current_utilization"] / (1 - g) if nominal else None,
                "topology_feasible": row["count"],
                "reoptimized_area_um2": selected["union_area_um2"] if selected else None,
                "reoptimized_derated_utilization": selected["peak_current_utilization"] / (1 - g) if selected else None,
                "reoptimized_assignment": selected["assignment"] if selected else None,
            })
        result["current_guardband"] = rows
    return result, perf_counter() - start
