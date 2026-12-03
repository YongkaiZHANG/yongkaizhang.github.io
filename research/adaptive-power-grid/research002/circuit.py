"""Flat and independently compiled IP-only DC networks in V, A, and siemens."""

from dataclasses import dataclass
import hashlib
import json

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu


def incidence(n, endpoints):
    """One row per branch, oriented from endpoint 0 to endpoint 1."""
    ends = np.asarray(endpoints, dtype=int).reshape(-1, 2)
    return sparse.csr_matrix((np.tile([1., -1.], len(ends)),
                              (np.repeat(np.arange(len(ends)), 2), ends.flatten())),
                             shape=(len(ends), n))


def stamped(B, conductance):
    return (B.T @ B.multiply(conductance[:, None])).tocsc()


@dataclass(frozen=True)
class IP:
    """Ports come first. Injection columns are constant, z1, z2."""
    nodes: int
    ports: int
    ends: tuple
    resistances: tuple
    injections: tuple
    load_pairs: tuple
    voltage_floor: float
    current_limit: float

    @property
    def conductance(self):
        return 1 / np.asarray(self.resistances)

    def descriptor(self):
        return {key: value for key, value in vars(self).items()}

    def fingerprint(self):
        return hashlib.sha256(json.dumps(self.descriptor(), sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Contract:
    fingerprint: str
    S: np.ndarray
    eta: np.ndarray
    voltage_from_ports: np.ndarray
    voltage_from_workload: np.ndarray
    current_from_ports: np.ndarray
    current_from_workload: np.ndarray

    def recover(self, port_volts):
        return (self.voltage_from_ports @ port_volts + self.voltage_from_workload,
                self.current_from_ports @ port_volts + self.current_from_workload)

    def export(self):
        return {'schema_version': 1, **{key: value.tolist() if isinstance(value, np.ndarray) else value
                                      for key, value in vars(self).items()}}

    @classmethod
    def from_export(cls, raw, expected_fingerprint):
        keys = ('S', 'eta', 'voltage_from_ports', 'voltage_from_workload',
                'current_from_ports', 'current_from_workload')
        if raw.get('schema_version') != 1 or raw.get('fingerprint') != expected_fingerprint:
            raise ValueError('Contract version or IP fingerprint mismatch')
        arrays = [np.asarray(raw[key], dtype=float) for key in keys]
        S, eta, A, Q, H, J = arrays
        if S.ndim != 2 or A.ndim != 2 or H.ndim != 2:
            raise ValueError('Invalid contract coefficient ranks')
        p, nodes, branches = len(S), len(A), len(H)
        shapes = [(p,p),(p,3),(nodes,p),(nodes,3),(branches,p),(branches,3)]
        if not p or nodes < p or any(value.shape != shape or not np.isfinite(value).all()
                                     for value,shape in zip(arrays,shapes)):
            raise ValueError('Invalid contract coefficients')
        return cls(raw['fingerprint'],*arrays)


def compile_ip(ip):
    B = incidence(ip.nodes, ip.ends)
    K = stamped(B, ip.conductance).toarray()
    J = np.asarray(ip.injections)
    p = ip.ports
    if not np.allclose(J.sum(axis=0), 0, atol=1e-14):
        raise ValueError('An isolated IP must have balanced current injection')
    passive = K.copy()
    passive[np.diag_indices_from(passive)] = 0
    _, groups = connected_components(sparse.csr_matrix(passive), directed=False)
    if set(groups) - set(groups[:p]):
        raise ValueError('IP has a floating internal component')
    solve = np.linalg.solve(K[p:, p:], np.column_stack((-K[p:, :p], J[p:])))
    A = np.vstack((np.eye(p), solve[:, :p]))
    Q = np.vstack((np.zeros((p, 3)), solve[:, p:]))
    S = K[:p] @ A
    eta = K[:p] @ Q - J[:p]
    return Contract(ip.fingerprint(), S, eta, A, Q,
                    ip.conductance[:, None] * (B @ A), ip.conductance[:, None] * (B @ Q))


@dataclass(frozen=True)
class Attachment:
    label: str
    terminals: tuple
    ip: IP


@dataclass
class Solution:
    voltage: np.ndarray
    ip_voltage: list
    ip_current: list
    edge_current: np.ndarray
    K: sparse.csc_matrix
    lu: object
    free: np.ndarray


class Network:
    """Top-level sources fix absolute voltage. IP contracts never see top metal."""

    def __init__(self, nodes, ends, fixed, attachments):
        self.nodes = nodes
        self.ends = tuple(ends)
        self.fixed = dict(fixed)
        self.attachments = tuple(attachments)
        self.B = incidence(nodes, ends)
        internals = nodes
        all_ends = list(ends)
        inject = [np.zeros((nodes, 3))]
        self.mappings = []
        self.ip_slices = []
        for binding in self.attachments:
            ip = binding.ip
            if len(binding.terminals) != ip.ports:
                raise ValueError('Port map does not match the IP')
            local = np.r_[binding.terminals, np.arange(internals, internals + ip.nodes - ip.ports)]
            self.mappings.append(local)
            internals += ip.nodes - ip.ports
            start = len(all_ends)
            all_ends.extend(tuple(local[list(pair)]) for pair in ip.ends)
            self.ip_slices.append(slice(start, len(all_ends)))
            inject.append(np.asarray(ip.injections[ip.ports:]))
            np.add.at(inject[0], list(binding.terminals), np.asarray(ip.injections[:ip.ports]))
        self.all_ends = tuple(all_ends)
        self.full_B = incidence(internals, all_ends)
        self.full_J = np.vstack(inject)
        self.ip_g = np.concatenate([a.ip.conductance for a in self.attachments]) if self.attachments else np.empty(0)
        self.source_ix = np.asarray(sorted(fixed), dtype=int)
        self.source_vals = np.asarray([fixed[i] for i in self.source_ix])
        self.top_free = np.asarray([i for i in range(nodes) if i not in fixed], dtype=int)
        self.full_free = np.r_[self.top_free, np.arange(nodes, internals)]

    def compile(self):
        return tuple(compile_ip(a.ip) for a in self.attachments)

    def prepare_reduced(self, contracts):
        """Check model revisions against the flat fixture before preparing assembly."""
        if len(contracts) != len(self.attachments):
            raise ValueError('One contract is required per IP binding')
        for binding,contract in zip(self.attachments,contracts):
            if contract.fingerprint != binding.ip.fingerprint():
                raise ValueError('IP contract no longer matches the binding')
        return assemble_ports(self.nodes,[(a.terminals,c) for a,c in zip(self.attachments,contracts)])

    def factor(self, K, J, free):
        vp = np.zeros(J.shape)
        vp[self.source_ix, 0] = self.source_vals
        reduced = K[free][:, free].tocsc()
        adjacency = K.copy()
        adjacency.setdiag(0)
        adjacency.eliminate_zeros()
        _, components = connected_components(adjacency, directed=False)
        if set(components) - set(components[self.source_ix]):
            raise ValueError('A passive component has no voltage reference')
        lu = splu(reduced, permc_spec='COLAMD')
        vp[free] = lu.solve(J[free] - K[free][:, self.source_ix] @ vp[self.source_ix])
        return vp, lu

    def solve(self, g, reduced=None):
        if not np.isfinite(g).all() or np.any(g < 0):
            raise ValueError('Invalid external branch conductance')
        if reduced is None:
            all_g = np.r_[g, self.ip_g]
            K = stamped(self.full_B, all_g)
            full, lu = self.factor(K, self.full_J, self.full_free)
            voltage = full[:self.nodes]
            ip_voltage = [full[ix] for ix in self.mappings]
            currents = all_g[:, None] * (self.full_B @ full)
            return Solution(voltage, ip_voltage, [currents[part] for part in self.ip_slices],
                            currents[:len(g)], K, lu, self.full_free)
        contracts, correction, J = reduced
        K = stamped(self.B, g) + correction
        voltage, lu = self.factor(K, J, self.top_free)
        ip_result = [contract.recover(voltage[list(terminals)]) for terminals,contract in contracts]
        return Solution(voltage, [v for v, _ in ip_result], [i for _, i in ip_result],
                        g[:, None] * (self.B @ voltage), K, lu, self.top_free)

    def full_voltage(self, solution):
        return np.vstack([solution.voltage, *(v[a.ip.ports:] for a, v
                                              in zip(self.attachments, solution.ip_voltage))])

    def residual(self, solution, g, loads):
        full = self.full_voltage(solution) @ loads.T
        currents = np.r_[g, self.ip_g][:, None] * (self.full_B @ full)
        mismatch = self.full_B.T @ currents - self.full_J @ loads.T
        length = max(float(np.max(np.abs(currents))), 1e-15)
        absolute = float(np.max(np.abs(mismatch[self.full_free])))
        source_balance = float(np.max(np.abs(mismatch[self.source_ix].sum(axis=0))))
        return {'kcl_A': absolute, 'scaled_kcl': absolute / length, 'source_balance_A': source_balance}


def assemble_ports(nodes, bindings):
    """Assemble exported contracts from public port indices without internal devices."""
    bindings = tuple(bindings)
    rows,cols,values = [],[],[]
    J = np.zeros((nodes,3))
    for terminals,contract in bindings:
        p = np.asarray(terminals,dtype=int)
        if p.shape != (len(contract.S),) or np.any(p < 0) or np.any(p >= nodes):
            raise ValueError('Invalid top-level port map')
        rows.extend(np.repeat(p,len(p)))
        cols.extend(np.tile(p,len(p)))
        values.extend(contract.S.flatten())
        np.add.at(J,p,-contract.eta)
    return bindings,sparse.csc_matrix((values,(rows,cols)),shape=(nodes,nodes)),J


def edge_derivative(network, solved, voltage, dg, edge, row, direct=0.):
    """Sensitivity of a scalar observation at specified voltages.

    row is d(observation)/d(full voltage); direct holds (d observation/d parameter) at fixed voltages.
    The absolute voltage branch drop includes any fixed source endpoint.
    """
    u, v = network.ends[edge]
    lam = np.zeros(len(row))
    lam[solved.free] = solved.lu.solve(row[solved.free], trans='T')
    return direct - dg * (lam[u] - lam[v]) * (voltage[u] - voltage[v])
