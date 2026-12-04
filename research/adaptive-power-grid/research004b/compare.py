"""Small matched optimizer experiments on geometry-read-back circuits."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from time import perf_counter

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from .extract import cut_capacity, extract, pass_limits, solve
from .fixture import CAPACITY_SCALE, LIMIT_V, PROFILE, RAILS, geometry, materialize, options
from .reference import rail_oracle


@dataclass(frozen=True)
class Candidate:
    circuit: object
    area: Fraction
    area_by_rail: tuple[Fraction, Fraction]


@dataclass(frozen=True)
class Response:
    area: Fraction
    resistance: float
    unit_utilization: float
    cut_a: Fraction
    d_r_d_w: dict[str, float]


WORKLOADS = {
    "width-and-topology": ("0.0004", "0.0006", "0.00078"),
    "parallel-recovery": ("0.00055", "0.0010", "0.0015"),
    "voltage-infeasible": ("0.0006", "0.0015", "0.0024"),
    "capacity-infeasible": ("0.0006", "0.0015", "0.008"),
}
PROBE_BUDGET = 32


def prepare(directory):
    """Materialize and independently check the whole finite catalog before methods run."""
    menu = options()
    candidates, responses = {}, [{}, {}]
    path = directory / "candidate.gds"
    max_error = 0.
    for design in product(menu, repeat=2):
        manifest, verification = materialize(path, design)
        circuit = extract(path, manifest)
        # With one uniform strip per active layer and no same-layer pair overlap,
        # exact per-rail areas add. Reconcile this with the actual GDS union.
        area = verification["union_area_dbu2"] * (PROFILE.dbu_nm / 1000)**2
        declared, _ = geometry(design)
        from_lengths = tuple(sum(m.box.area for m in declared if m.net == rail) * (PROFILE.dbu_nm / 1000)**2
                             for rail in RAILS)
        if sum(from_lengths) != area:
            raise RuntimeError("Physical area is inconsistent with the separable objective")
        candidates[design] = Candidate(circuit, area, from_lengths)
        state, _, _ = solve(circuit, [Fraction(1)])
        for i, rail in enumerate(RAILS):
            opt = design[i]
            terminal = circuit.ports[f"load.{rail}"]
            source = circuit.ports[f"source.{rail}"]
            y = terminal.y
            width = {"M1": opt.m1, "M2": opt.m2}
            signed_drop = state.voltage[circuit.nodes.index(source), 0] - state.voltage[circuit.nodes.index(terminal), 0]
            resist = float(abs(signed_drop))
            rail_utilization = 0.
            sensitivity = {"M1": 0., "M2": 0.}
            for j, branch in enumerate(circuit.branches):
                if branch.a.y != y:
                    continue
                rail_utilization = max(rail_utilization, float(abs(state.current[j, 0])) /
                                       float(branch.capacity_a * CAPACITY_SCALE))
                if branch.layer in width:
                    # For a 1 A test load, dR/dg = -(drop across the branch)^2.
                    sensitivity[branch.layer] -= float(state.current[j, 0]**2 * float(branch.ohms)) / width[branch.layer]
            reference = rail_oracle(opt, Fraction(1))
            max_error = max(max_error, abs(resist - float(reference[0])),
                            abs(rail_utilization - float(reference[1])))
            row = Response(from_lengths[i], round(resist, 10), round(rail_utilization, 8),
                           cut_capacity(circuit, rail), {k: round(v, 11) for k, v in sensitivity.items()})
            if previous := responses[i].get(opt):
                if abs(previous.resistance - row.resistance) > 1e-10 or abs(previous.unit_utilization - row.unit_utilization) > 1e-8:
                    raise RuntimeError("Rail response unexpectedly depends on the other rail")
            responses[i][opt] = row
    if max_error > 1e-8:
        raise RuntimeError("Extracted unit response differs from the independent analytical oracle")
    return candidates, tuple(responses), max_error


class Evaluator:
    def __init__(self, candidates, loads, budget=PROBE_BUDGET):
        self.candidates = candidates
        self.loads = loads
        self.budget = budget
        self.probes = 0

    def observe(self, design, alpha=Fraction(1)):
        if self.probes >= self.budget:
            return None
        self.probes += 1
        _, voltage, utilization = solve(self.candidates[design].circuit, (i*alpha for i in self.loads))
        return min(voltage), max(utilization)

    def report(self, design=None, observed=None, *, status=None, **details):
        if design is not None and observed is not None:
            v, u = observed
            if pass_limits([v], [u]):
                return {"status": "feasible", "design": design, "area_um2": self.candidates[design].area,
                        "worst_voltage_v": round(float(v), 10), "peak_utilization": round(float(u), 10),
                        "solver_probes": self.probes, **details}
        return {"status": status or "search-exhausted", "solver_probes": self.probes, **details}


def feasible(sample):
    return sample is not None and pass_limits([sample[0]], [sample[1]])


def deficit(observed):
    if observed is None:
        return float("inf")
    return 100 * max(0., float(LIMIT_V) - observed[0]) + max(0., observed[1] - 1)


def uniform(evaluate, responses):
    choices = [(option, option) for option in sorted(responses[0], key=lambda o: (responses[0][o].area, o))]
    for design in choices:
        reading = evaluate.observe(design)
        if feasible(reading):
            return evaluate.report(design, reading)
    return evaluate.report()


def neighbours(design, responses):
    for rail, lane in enumerate(responses):
        for option in lane:
            if option != design[rail]:
                yield rail, option, (*design[:rail], option, *design[rail + 1:])


def prune(evaluate, responses, design, observed):
    cost = evaluate.candidates[design].area
    improving = sorted({trial for _, _, trial in neighbours(design, responses)
                        if evaluate.candidates[trial].area < cost},
                       key=lambda d: (evaluate.candidates[d].area, d))
    for trial in improving:
        reading = evaluate.observe(trial)
        if feasible(reading):
            design, observed = trial, reading
            break
    return design, observed


def gradient(evaluate, responses):
    """Discrete projected adjoint on fixed topologies, with separate topology probes."""
    current = (min(responses[0]), min(responses[1]))
    reading = evaluate.observe(current)
    seen = {current}
    while reading is not None and not feasible(reading) and evaluate.probes < evaluate.budget:
        scores = []
        for rail, option, trial in neighbours(current, responses):
            if trial in seen:
                continue
            old = current[rail]
            previous = responses[rail][old]
            if bool(old.m2) == bool(option.m2):
                predicted = previous.d_r_d_w["M1"] * (option.m1 - old.m1)
                predicted += previous.d_r_d_w["M2"] * (option.m2 - old.m2)
                if predicted >= 0:
                    continue
                cost = max(1e-12, float(responses[rail][option].area - previous.area))
                scores.append((0, predicted/cost, trial))
            else:
                # A continuous width gradient is undefined at appearance of a strap.
                scores.append((1, float(responses[rail][option].area), trial))
        for _, _, trial in sorted(scores):
            seen.add(trial)
            attempt = evaluate.observe(trial)
            if deficit(attempt) < deficit(reading) - 1e-12:
                current, reading = trial, attempt
                break
        else:
            break
    if feasible(reading):
        current, reading = prune(evaluate, responses, current, reading)
    return evaluate.report(current, reading)


def dcfo(evaluate, responses, continuation=True):
    """Cut-informed repair with bounded robust full-load acceptance."""
    current = (min(responses[0]), min(responses[1]))
    upper = min(max(r.cut_a for r in rail.values()) for rail in responses)
    peak = max(evaluate.loads)
    if peak > upper:
        return evaluate.report(status="proven-infeasible", capacity_upper_a=upper, alpha_reached=0.)
    alpha = Fraction(0)
    step = Fraction(1, 4) if continuation else Fraction(1)
    reading = None
    trace = []
    pruned = 0
    while alpha < 1 and evaluate.probes < evaluate.budget and step >= Fraction(1, 16):
        target = min(alpha + step, 1)
        trial = current
        attempt = evaluate.observe(trial, target)
        visited = {trial}
        while attempt is not None and not feasible(attempt) and evaluate.probes < evaluate.budget:
            candidates = []
            for _, _, edit in neighbours(trial, responses):
                if edit in visited:
                    continue
                rows = [r[o] for r, o in zip(responses, edit, strict=True)]
                if any(row.cut_a < peak * target for row in rows):
                    pruned += 1
                    continue
                # A graph cut is necessary, then actual signed flow and voltage
                # determine ranking and a fresh extracted solve controls acceptance.
                v = 1 - float(peak * target) * sum(r.resistance for r in rows)
                u = float(peak * target) * max(r.unit_utilization for r in rows)
                candidates.append((deficit((v, u)), evaluate.candidates[edit].area, edit))
            repaired = False
            for _, _, edit in sorted(candidates):
                visited.add(edit)
                check = evaluate.observe(edit, target)
                if deficit(check) < deficit(attempt) - 1e-12:
                    trial, attempt = edit, check
                    repaired = True
                    break
            if not repaired:
                break
        if not feasible(attempt):
            if not continuation:
                break
            step /= 2
            continue
        alpha, current, reading = target, trial, attempt
        trace.append(float(alpha))
    if alpha == 1:
        current, reading = prune(evaluate, responses, current, reading)
        return evaluate.report(current, reading, alpha_reached=1., accepted_alpha=trace, cut_pruned=pruned)
    return evaluate.report(alpha_reached=float(alpha), accepted_alpha=trace, cut_pruned=pruned)


def option_milp(evaluate, responses):
    """An exact one-hot MILP for the separable two-rail fixture."""
    menu = tuple(responses[0])
    rows = [r[o] for r in responses for o in menu]
    n = len(menu)
    costs = [float(r.area) for r in rows]
    matrix = [[*([1.] * n), *([0.] * n)], [*([0.] * n), *([1.] * n)]]
    lower, upper = [1., 1.], [1., 1.]
    for load in evaluate.loads:
        matrix.append([float(load) * r.resistance for r in rows])
        lower.append(-np.inf)
        upper.append(float(1 - LIMIT_V))
        for i in range(2):
            matrix.append([float(load) * r.unit_utilization if j // n == i else 0.
                           for j, r in enumerate(rows)])
            lower.append(-np.inf)
            upper.append(1.)
    result = milp(costs, integrality=np.ones(2*n), bounds=Bounds(0., 1.),
                  constraints=LinearConstraint(matrix, lower, upper),
                  options={"mip_rel_gap": 0., "time_limit": 10.})
    if result.status == 2:
        return evaluate.report(status="proven-infeasible", highs_status=2)
    if result.status != 0:
        return evaluate.report(highs_status=int(result.status))
    selection = tuple(menu[int(np.argmax(v))] for v in (result.x[:n], result.x[n:]))
    reading = evaluate.observe(selection)
    if not feasible(reading) or abs(float(evaluate.candidates[selection].area) - result.fun) > 1e-10:
        raise RuntimeError("MILP answer did not pass the extracted reference")
    return evaluate.report(selection, reading, highs_status=0,
                           dual_bound_um2=round(float(result.mip_dual_bound), 10))


def exhaustive(evaluate, responses):
    winner = None
    count = 0
    for design, item in sorted(evaluate.candidates.items(), key=lambda row: (row[1].area, row[0])):
        reading = evaluate.observe(design)
        if feasible(reading):
            count += 1
            if winner is None:
                winner = (design, reading)
    if winner is None:
        return evaluate.report(status="proven-infeasible", feasible_designs=count)
    return evaluate.report(*winner, feasible_designs=count)


def compare(candidates, responses):
    results, elapsed = {}, {}
    methods = {"uniform": uniform, "projected_adjoint": gradient, "dcfo_continuation": dcfo,
               "dcfo_direct": lambda e, r: dcfo(e, r, continuation=False),
               "highs_option_milp": option_milp, "exhaustive_reference": exhaustive}
    for label, loads in WORKLOADS.items():
        results[label], elapsed[label] = {}, {}
        for name, run in methods.items():
            budget = len(candidates) if run is exhaustive else PROBE_BUDGET
            evaluate = Evaluator(candidates, tuple(Fraction(i) for i in loads), budget=budget)
            start = perf_counter()
            results[label][name] = run(evaluate, responses)
            elapsed[label][name] = perf_counter() - start
        reference, highs = [results[label][name] for name in ("exhaustive_reference", "highs_option_milp")]
        if (reference["status"] != highs["status"] or reference.get("area_um2") != highs.get("area_um2")):
            raise RuntimeError(f"MILP and exhaustive reference diverge on {label}")
    return results, elapsed
