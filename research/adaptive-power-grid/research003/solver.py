"""Grounded affine DC solves and isolated CHOLMOD edit transactions."""

from dataclasses import dataclass
from time import perf_counter

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu
from sksparse.cholmod import analyze, CholmodError


@dataclass(frozen=True)
class Graph:
    ends: tuple
    injections: tuple
    sources: tuple

    def __post_init__(self):
        J = np.asarray(self.injections, dtype=float)
        if J.ndim != 2 or not J.size or not np.isfinite(J).all():
            raise ValueError('Invalid affine injection table')
        if not self.sources or len({i for i,_ in self.sources}) != len(self.sources):
            raise ValueError('Each fixed voltage node needs one explicit source')
        if any(not 0<=i<len(J) or len(row)!=J.shape[1] or not np.isfinite(row).all()
               for i,row in self.sources):
            raise ValueError('Invalid fixed voltage coefficients')
        if any(not (0<=u<len(J) and 0<=v<len(J) and u!=v) for u,v in self.ends):
            raise ValueError('Invalid branch endpoints')


class System:
    def __init__(self,graph):
        self.graph = graph
        self.J = np.asarray(graph.injections,dtype=float)
        self.fixed = np.asarray([i for i,_ in graph.sources],dtype=int)
        self.source = np.asarray([v for _,v in graph.sources])
        self.free = np.asarray(sorted(set(range(len(self.J)))-set(self.fixed)),dtype=int)
        self.ends = np.asarray(graph.ends,dtype=int).reshape(-1,2)
        row = np.repeat(np.arange(len(self.ends)),2)
        self.B = sparse.csr_matrix((np.tile([1.,-1.],len(self.ends)),(row,self.ends.ravel())),
                                   shape=(len(self.ends),len(self.J)))
        self.A = self.B[:,self.free].tocsc()
        self.source_drops = self.B[:,self.fixed] @ self.source

    def checked(self,g):
        g = np.asarray(g,dtype=float)
        if g.shape != (len(self.ends),) or not np.isfinite(g).all() or np.any(g<0):
            raise ValueError('Invalid conductances')
        e = self.ends[g>0]
        adjacency = sparse.coo_matrix((np.ones(len(e)),(e[:,0],e[:,1])),
                                      shape=(len(self.J),len(self.J)))
        _, groups = connected_components(adjacency,directed=False)
        if not np.isin(groups,groups[self.fixed]).all():
            raise ValueError('Floating passive component')
        return g

    def stamp(self,g):
        K = (self.A.T @ self.A.multiply(g[:,None])).tocsc()
        K.sort_indices()
        return K,self.J[self.free] - self.A.T @ (g[:,None]*self.source_drops)

    def update_stamp(self,state,g):
        ix = np.flatnonzero(g!=state.g)
        A = self.A[ix]
        d = g[ix]-state.g[ix]
        K = (state.K + A.T @ A.multiply(d[:,None])).tocsc()
        K.sort_indices()
        return K,state.rhs - A.T @ (d[:,None]*self.source_drops[ix])

    def observe(self,g,vfree):
        volt = np.empty_like(self.J)
        volt[self.fixed],volt[self.free] = self.source,vfree
        return volt,g[:,None]*(self.B@volt)

    def residual(self,K,rhs,voltage):
        res = np.max(np.abs(K@voltage-rhs),initial=0.)
        scale = np.max(np.abs(K)@np.abs(voltage)+np.abs(rhs),initial=1e-30)
        return float(res/scale)


@dataclass
class State:
    g: np.ndarray
    K: sparse.csc_matrix
    rhs: np.ndarray
    factor: object
    v: np.ndarray
    voltage: np.ndarray
    current: np.ndarray
    diagnostics: dict
    updates: int = 0


def same_pattern(A,B):
    return np.array_equal(A.indptr,B.indptr) and np.array_equal(A.indices,B.indices)


class Backend:
    REFRESH_AFTER = 32
    STAMP_TOL = 1e-12
    METHODS = ('superlu','cholmod_fresh','cholmod_symbolic','cholmod_update')

    def __init__(self,system,method):
        if method not in self.METHODS:
            raise ValueError('Unknown solver')
        self.system = system
        self.method = method
        self.incumbent = None

    def propose(self,conductances):
        sys = self.system
        start = perf_counter()
        g = sys.checked(conductances)
        preflight = perf_counter()-start
        state = self.incumbent
        update = self.method == 'cholmod_update' and state is not None
        start = perf_counter()
        K,rhs = sys.update_stamp(state,g) if update else sys.stamp(g)
        assembly = perf_counter()-start
        stage = {'preflight_s':preflight,'assembly_s':assembly,'ordering_s':0.,
                 'numeric_s':0.,'copy_s':0.,'guard_s':0.,'modify_s':0.}
        path = self.method
        fallback = None
        update_count = 0

        def fresh_cholmod():
            t = perf_counter()
            F = analyze(K,mode='simplicial',ordering_method='amd')
            stage['ordering_s'] += perf_counter()-t
            t = perf_counter()
            F.cholesky_inplace(K)
            stage['numeric_s'] += perf_counter()-t
            return F

        if self.method == 'superlu':
            t = perf_counter()
            F = splu(K,permc_spec='COLAMD')
            stage['numeric_s'] += perf_counter()-t
        elif self.method == 'cholmod_symbolic' and state is not None and same_pattern(K,state.K):
            t = perf_counter()
            F = state.factor.copy()
            stage['copy_s'] += perf_counter()-t
            t = perf_counter()
            F.cholesky_inplace(K)
            stage['numeric_s'] += perf_counter()-t
        elif update and state.updates >= self.REFRESH_AFTER:
            t = perf_counter()
            rebuilt_K, rebuilt_rhs = sys.stamp(g)
            delta = (K - rebuilt_K).tocoo()
            reference = np.asarray(rebuilt_K[delta.row, delta.col]).ravel() if delta.nnz else np.empty(0)
            matrix_ok = np.all(np.abs(delta.data) <= self.STAMP_TOL * (1 + np.abs(reference)))
            rhs_ok = np.allclose(rhs, rebuilt_rhs, rtol=self.STAMP_TOL, atol=self.STAMP_TOL)
            stage['stamp_check_s'] = perf_counter()-t
            stage['stamp_check_matrix_max_S'] = float(np.max(np.abs(delta.data), initial=0.))
            stage['stamp_check_rhs_max_A'] = float(np.max(np.abs(rhs - rebuilt_rhs), initial=0.))
            fallback = 'periodic_refactor' if matrix_ok and rhs_ok else 'stamp_drift'
            K,rhs = rebuilt_K,rebuilt_rhs
            F = fresh_cholmod()
            path = 'cholmod_fresh'
        elif update:
            t = perf_counter()
            ix = np.flatnonzero(g!=state.g)
            ix = ix[np.asarray(sys.A[ix].getnnz(axis=1))>0]
            d = g[ix]-state.g[ix]
            B = sys.A[ix].T.tocsc()
            try:
                F = state.factor.copy()
                stage['copy_s'] += perf_counter()-t
                positive = d>0
                negative = d<0
                if positive.any():
                    t = perf_counter()
                    F.update_inplace(B[:,positive].multiply(np.sqrt(d[positive])).tocsc())
                    stage['modify_s'] += perf_counter()-t
                if negative.any():
                    t = perf_counter()
                    U = B[:,negative].multiply(np.sqrt(-d[negative])).tocsc()
                    bound = np.eye(U.shape[1])-U.T @ F.solve_A(U.toarray())
                    margin = float(np.linalg.eigvalsh((bound+bound.T)/2)[0])
                    stage['guard_s'] += perf_counter()-t
                    stage['downdate_margin'] = margin
                    if margin <= 1e-9:
                        raise ValueError('downdate_margin')
                    t = perf_counter()
                    F.update_inplace(U,subtract=True)
                    stage['modify_s'] += perf_counter()-t
                update_count = state.updates+1
            except (CholmodError,ValueError) as error:
                fallback = str(error) if isinstance(error,ValueError) else type(error).__name__
                # Use a fresh direct stamp instead of the accumulated transaction.
                t = perf_counter()
                K,rhs = sys.stamp(g)
                stage['assembly_s'] += perf_counter()-t
                F = fresh_cholmod()
                path = 'cholmod_fresh'
        else:
            F = fresh_cholmod()
            path = 'cholmod_fresh'
            if self.method == 'cholmod_symbolic' and state is not None:
                fallback = 'sparsity_pattern_changed'
        t = perf_counter()
        v = F.solve(rhs) if self.method == 'superlu' else F.solve_A(rhs)
        stage['solve_s'] = perf_counter()-t
        t = perf_counter()
        residual = sys.residual(K,rhs,v)
        if not np.isfinite(v).all() or residual>1e-11:
            if self.method != 'cholmod_update' or path == 'cholmod_fresh':
                raise ArithmeticError('Unacceptable grounded residual')
            fallback = 'residual_guard'
            update_count = 0
            path = 'cholmod_fresh'
            K,rhs = sys.stamp(g)
            F = fresh_cholmod()
            v = F.solve_A(rhs)
            residual = sys.residual(K,rhs,v)
            if not np.isfinite(v).all() or residual>1e-11:
                raise ArithmeticError('Unacceptable fresh grounded residual')
        voltage,current = sys.observe(g,v)
        stage['verify_recover_s'] = perf_counter()-t
        return State(g.copy(),K,rhs,F,v,voltage,current,
                     {**stage,'residual':residual,'path':path,'fallback':fallback},
                     updates=update_count)

    def solve_load_edit(self,injections):
        """Reuse only when topology, conductance and source coefficients stay fixed."""
        if self.incumbent is None:
            raise ValueError('A load edit needs a factorized incumbent')
        sys,state=self.system,self.incumbent
        J=np.asarray(injections,dtype=float)
        if J.shape!=sys.J.shape or not np.isfinite(J).all():
            raise ValueError('Invalid replacement load coefficients')
        rhs=state.rhs-sys.J[sys.free]+J[sys.free]
        v=state.factor.solve(rhs) if self.method=='superlu' else state.factor.solve_A(rhs)
        if not np.isfinite(v).all() or sys.residual(state.K,rhs,v)>1e-11:
            raise ArithmeticError('Unacceptable load-edit residual')
        return sys.observe(state.g,v)

    def commit(self,candidate):
        self.incumbent = candidate

    @staticmethod
    def factor_nnz(state):
        if hasattr(state.factor,'U'):
            return state.factor.L.nnz+state.factor.U.nnz
        L,D = state.factor.L_D()
        return L.nnz, D.nnz
