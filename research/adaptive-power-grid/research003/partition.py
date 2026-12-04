"""Exact geometric grouping with retained source and cross-group terminals."""

import numpy as np
from scipy import sparse
from sksparse.cholmod import cholesky

from scipy.sparse.linalg import splu

from .solver import System


class Partition:
    def __init__(self,system: System,groups,ports=()):
        if len(groups) != len(system.J):
            raise ValueError('One group assignment per explicit node')
        retained = set(system.fixed)|set(ports)
        for u,v in system.graph.ends:
            if groups[u] != groups[v]:
                retained.update((u,v))
        self.retained = np.asarray(sorted(retained-set(system.fixed)),dtype=int)
        free_idx = {v:i for i,v in enumerate(system.free)}
        self.boundary = np.asarray([free_idx[i] for i in self.retained],dtype=int)
        part = {}
        for i in system.free:
            if i not in retained:
                part.setdefault(groups[i],[]).append(free_idx[i])
        self.parts = tuple(np.asarray(indices) for indices in part.values())
        self.system = system

    def solve(self,g,method):
        sys = self.system
        g = sys.checked(g)
        K,rhs = sys.stamp(g)
        p = self.boundary
        S = K[p][:,p].copy()
        q = rhs[p].copy()
        maps = []
        delta_rows,delta_cols,delta_vals = [],[],[]
        for ix in self.parts:
            A = K[ix][:,ix].tocsc()
            coupling = K[ix][:,p].tocsc()
            ports = np.flatnonzero(np.diff(coupling.indptr))
            cross = coupling[:,ports].toarray()
            data = np.column_stack((cross,rhs[ix]))
            recovery = (cholesky(A,mode='simplicial').solve_A(data) if method == 'cholmod'
                        else splu(A,permc_spec='COLAMD').solve(data))
            Ainv_cross, Ainv_rhs = np.split(recovery,[len(ports)],axis=1)
            correction = cross.T @ Ainv_cross
            delta_rows.extend(np.repeat(ports,len(ports)))
            delta_cols.extend(np.tile(ports,len(ports)))
            delta_vals.extend(-correction.ravel())
            q[ports] -= cross.T @ Ainv_rhs
            maps.append((ix,ports,Ainv_cross,Ainv_rhs))
        S += sparse.csc_matrix((delta_vals,(delta_rows,delta_cols)),shape=S.shape)
        v = np.empty_like(rhs)
        nfactor = 0
        if len(p):
            if method == 'cholmod':
                factor = cholesky(S,mode='simplicial',ordering_method='amd')
                v[p] = factor.solve_A(q)
                nfactor = factor.L().nnz
            elif method == 'superlu':
                factor = splu(S,permc_spec='COLAMD')
                v[p] = factor.solve(q)
                nfactor = factor.L.nnz+factor.U.nnz
            else:
                raise ValueError('Unsupported boundary solver')
        for ix,ports,Ainv_cross,Ainv_rhs in maps:
            v[ix] = Ainv_rhs-Ainv_cross@v[p[ports]]
        if sys.residual(K,rhs,v)>1e-11:
            raise ArithmeticError('Invalid recovered partition residual')
        return (*sys.observe(g,v),{'groups_with_interiors':len(self.parts),'retained_free':len(p),
                                  'eliminated_free':len(sys.free)-len(p),'boundary_matrix_nnz':S.nnz,
                                  'boundary_factor_nnz':nfactor})
