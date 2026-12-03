"""Common exact robust evaluator and deterministic discrete search policies."""

from dataclasses import dataclass
from itertools import product

import numpy as np


TOL = 1e-8


@dataclass
class Evaluation:
    mesh: object
    levels: np.ndarray
    solved: object
    currents: np.ndarray
    coefficients: np.ndarray
    values: np.ndarray
    labels: list
    cost: float
    geometry: dict | None = None

    @property
    def worst(self):
        return float(self.values.max())

    @property
    def feasible(self):
        return self.worst <= TOL

    @property
    def merit(self):
        positive = np.maximum(0, self.values)
        return float(positive.max() + np.mean(np.sort(positive.flatten())[-12:]))

    @property
    def order(self):
        return (0, round(self.cost, 8)) if self.feasible else (1, round(self.merit, 11), round(self.cost, 8))

    def record(self, workloads, n=None):
        k, vertex = np.unravel_index(self.values.argmax(), self.values.shape)
        v = self.solved.voltage @ workloads.T
        vdd = np.asarray([p[0] == 'VDD' for p in self.mesh.nodes])
        drop = [float((1 - v[vdd]).max()), float(v[~vdd].max())]
        effective = [float(np.min((value[a]-value[b]) @ workloads.T))
                     for ip,value in zip(self.mesh.bindings, self.solved.ip_voltage) for a,b in ip.ip.load_pairs]
        result = {'feasible': self.feasible, 'cost_equivalent_um2': self.cost,
                  'maximum_normalized_violation': self.worst,
                  'violated_rows': int((self.values.max(axis=1) > TOL).sum()),
                  'witness': {'observation': self.labels[k], 'z': workloads[vertex,1:].tolist()},
                  'maximum_vdd_drop_V': drop[0], 'maximum_vss_rise_V': drop[1],
                  'minimum_internal_differential_V': min(effective),
                  'matrix_nnz': int(self.solved.K.nnz),
                  'factor_nnz': int(self.solved.lu.L.nnz + self.solved.lu.U.nnz)}
        # Maximum external utilization is evaluated from the signed physical currents.
        _, caps = self.mesh.electrical(self.levels)
        active = caps > 0
        result['maximum_external_utilization'] = float(np.max(np.abs(self.currents[active] @ workloads.T) /
                                                              caps[active,None]))
        if n is not None:
            result['evaluated_candidates'] = n
        return result


def evaluate(mesh, levels, workloads, *, prepared=None, geometry=False):
    conductance, caps = mesh.electrical(levels)
    solved = mesh.network.solve(conductance, prepared)
    currents = solved.edge_current
    # Limit rows are normalized so that values <= 0 satisfy the corresponding constraint.
    util = currents / np.where(caps > 0, caps, 1.)[:,None]
    rows = [util.copy(), -util]
    labels = [('external', i, 1) for i in range(len(caps))]
    labels += [('external', i, -1) for i in range(len(caps))]
    for j,(binding,v,c) in enumerate(zip(mesh.bindings, solved.ip_voltage, solved.ip_current)):
        ip = binding.ip
        for a,b in ip.load_pairs:
            scale = 1-ip.voltage_floor
            rows.append((v[b]-v[a])[None,:]/scale)
            rows[-1][0,0] += 1/scale
            labels.append(('differential', j, a, b))
        rows.extend([c/ip.current_limit, -c/ip.current_limit])
        labels.extend(('internal_current', j, i, sign) for sign in (1,-1) for i in range(len(c)))
    coefficients = np.vstack(rows)
    coefficients[:,0] -= 1
    values = coefficients @ workloads.T
    shapes = mesh.verify_geometry(levels) if geometry else None
    return Evaluation(mesh,levels.copy(),solved,currents,coefficients,values,labels,mesh.cost(levels),shapes)


def sensitivity(state, workloads, *, limit=12):
    """First-order gradients of currently critical normalized rows in physical width/cut units."""
    mesh = state.mesh
    nw = mesh.network
    v = nw.full_voltage(state.solved)
    e_g, e_cap = mesh.electrical(state.levels)
    order = np.argsort(-state.values.max(axis=1), kind='stable')[:limit]
    one_hot = state.values.argmax(axis=1)
    result = []
    for k in order:
        mode = workloads[one_hot[k]]
        volts = v @ mode
        drop = nw.B @ volts[:nw.nodes]
        row = np.zeros(len(v))
        direct = np.zeros(len(e_g))
        name,*values = state.labels[k]
        if name == 'external':
            i, sign = values
            if e_cap[i] == 0:
                result.append(np.zeros(len(e_g)))
                continue
            u,w = nw.ends[i]
            factor = sign*e_g[i]/e_cap[i]
            row[[u,w]] = [factor,-factor]
            # d(g*drop/c)/dx includes the conductance and capacity derivatives.
            direct[i] = sign*drop[i]*(mesh.g_rate[i]/e_cap[i] -
                                       e_g[i]*mesh.cap_rate[i]/e_cap[i]**2)
        elif name == 'differential':
            j,a,b = values
            aa,bb = nw.mappings[j][[a,b]]
            scale = 1-mesh.bindings[j].ip.voltage_floor
            row[[aa,bb]] = [-1/scale,1/scale]
        else:
            j,i,sign = values
            ip = mesh.bindings[j].ip
            a,b = nw.mappings[j][list(ip.ends[i])]
            factor = sign*ip.conductance[i]/ip.current_limit
            row[[a,b]] = [factor,-factor]
        lam = np.zeros(len(row))
        lam[state.solved.free] = state.solved.lu.solve(row[state.solved.free], trans='T')
        result.append(direct - mesh.g_rate * (nw.B @ lam[:nw.nodes]) * drop)
    return np.asarray(result)


def uniform_sweep(mesh, workloads):
    designs = []
    for wire,via in product(range(1,4),repeat=2):
        levels = mesh.uniform(wire,via)
        candidate = evaluate(mesh,levels,workloads)
        designs.append((candidate, wire, via))
    best, wire, via = min(designs,key=lambda item:item[0].order)
    return best, {'wire_level': wire, 'via_level': via, 'candidates': len(designs),
                  'feasible_candidates': sum(item[0].feasible for item in designs)}


def ranked_candidates(state, workloads, method, topology):
    mesh,levels = state.mesh,state.levels
    caps = mesh.electrical(levels)[1]
    pressure = np.max(np.abs(state.currents @ workloads.T),axis=1)
    pressure = pressure / np.where(caps > 0,caps,1.) if method == 'hotspot' else pressure
    physical = mesh.sizes(levels)
    gradient = sensitivity(state,workloads) if method == 'adjoint' else None
    ranking = []
    directions = (1,-1)
    for step in directions:
        if topology:
            indices = np.flatnonzero(levels == 0 if step == 1 else levels > 0)
            target = np.full(len(indices),3 if step == 1 else 0,dtype=int)
        else:
            possible = (levels+step <= 3) & (levels+step >= 1) & mesh.core
            indices = np.flatnonzero(possible)
            target = levels[indices]+step
        next_size = np.where(mesh.via[indices],mesh.cuts[target],mesh.widths[target])
        delta = next_size-physical[indices]
        cost_delta = mesh.weights[indices]*delta
        if gradient is not None:
            predictions = gradient[:,indices]*delta[None,:]
            change = np.mean(predictions,axis=0)
            score = change
            if state.feasible:
                # Favor resource savings with small predicted degradation.
                score = np.maximum(change,0.) / np.maximum(np.abs(cost_delta),1e-12)
                if step == 1:
                    score += 1.
            else:
                score -= np.maximum(-cost_delta,0.)*1e-6
        else:
            score = pressure[indices] if state.feasible else -step*pressure[indices]
            if state.feasible and step == 1:
                score += 100.
        ranking.extend(zip(score, -np.abs(cost_delta), indices, target))
    return sorted(ranking)


def optimize(initial,workloads,method,trial_budget,shortlist, *, topology=False):
    mesh,state = initial.mesh,initial
    history = [{'trials':0,'cost_equivalent_um2':state.cost,'merit':state.merit,'feasible':state.feasible}]
    trials = rejected = 0
    visited = {state.levels.tobytes()}
    stop = 'stalled'
    while trials < trial_budget:
        proposals = ranked_candidates(state,workloads,method,topology)
        best = state
        used = 0
        for _, _, index, value in proposals:
            levels = state.levels.copy()
            levels[index] = value
            signature = levels.tobytes()
            if signature in visited:
                continue
            visited.add(signature)
            used += 1
            trials += 1
            try:
                candidate = evaluate(mesh,levels,workloads,geometry=topology)
            except ValueError:
                rejected += 1
            else:
                if candidate.order < best.order:
                    best, chosen = candidate,int(index)
            if trials == trial_budget or used == shortlist:
                break
        if best is state:
            # Try another batch from the same state if the best-ranked edits failed.
            if used == 0:
                break
            continue
        history.append({'trials':trials,'cost_equivalent_um2':best.cost,'merit':best.merit,
                        'feasible':best.feasible,'edge':chosen,'before':int(state.levels[chosen]),
                        'after':int(best.levels[chosen]),'maximum_utilization':best.record(workloads)['maximum_external_utilization']})
        state = best
    if trials == trial_budget:
        stop = 'budget_exhausted'
    geometry = mesh.verify_geometry(state.levels)
    state.geometry = geometry
    return state, {'method':method,'stop':stop,'trials':trials,'illegal_candidates':rejected,
                   'status':'feasible' if state.feasible else 'unresolved_constraints',
                   'history':history,'topology_edits':sum((line.get('before',1)==0)!=(line.get('after',1)==0)
                                                        for line in history)}
