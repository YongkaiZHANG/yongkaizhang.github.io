"""Independent ngspice checks and analytic derivative verification."""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import numpy as np

from .circuit import edge_derivative


def ngspice(mesh, levels, mode):
    if not shutil.which('ngspice'):
        raise RuntimeError('ngspice is required for independent reproduction')
    deck = ['* Research 002 paired-rail fixture']
    network = mesh.network
    deck.extend(f'Vfix{i} n{i} 0 {value:.17g}' for i,value in network.fixed.items())
    counts = mesh.tech['cut_counts']
    widths = mesh.tech['widths_um']
    resistors = []
    for edge, level in zip(mesh.edges, levels):
        if not level:
            resistors.append(None)
            continue
        if edge.layer == 'V12':
            r = mesh.tech['via_R_ohm_per_cut'] / counts[level-1]
        else:
            length = np.linalg.norm(mesh.points[edge.u] - mesh.points[edge.v])
            r = length * mesh.tech['layers'][edge.layer]['sheet_ohm_per_square'] / widths[level-1]
        resistors.append((edge.u,edge.v,r))
    for bind, index in zip(mesh.bindings, network.mappings):
        for (u,v),r in zip(bind.ip.ends, bind.ip.resistances):
            resistors.append((index[u],index[v],r))
    for i,branch in enumerate(resistors):
        if branch is not None:
            u,v,r = branch
            deck.extend([f'R{i} n{u} b{i} {r:.17g}', f'Vprobe{i} b{i} n{v} 0'])
    J = network.full_J @ mode
    deck.extend(f'Iload{i} 0 n{i} {j:.17g}' for i,j in enumerate(J) if j)
    names = [f'v(n{i})' for i in range(len(J))]
    names += [f'i(Vprobe{i})' for i,branch in enumerate(resistors) if branch is not None]
    # One value per output line keeps the generated deck within ngspice command limits.
    deck.extend(['.control','set numdgt=17','set wr_singlescale','op','set appendwrite'])
    for start in range(0,len(names),24):
        deck.append('wrdata result.dat ' + ' '.join(names[start:start+24]))
    deck.extend(['quit','.endc','.end'])
    with TemporaryDirectory() as work:
        path = Path(work)
        (path/'reference.cir').write_text('\n'.join(deck)+'\n')
        subprocess.run(['ngspice','-b','reference.cir'],cwd=path,check=True,capture_output=True,text=True,timeout=60)
        rows = (path/'result.dat').read_text().splitlines()
        values = np.asarray([float(x) for line in rows for x in line.split()[1:]])
    if len(values) != len(names) or not np.isfinite(values).all():
        raise ValueError('ngspice output is missing expected data')
    currents = np.zeros(len(resistors))
    currents[[item is not None for item in resistors]] = values[len(J):]
    return values[:len(J)],currents


def spice_errors(mesh, levels, mode):
    g,_ = mesh.electrical(levels)
    nw = mesh.network
    solved = nw.solve(g)
    v,i = ngspice(mesh,levels,mode)
    currents = np.vstack([solved.edge_current,*solved.ip_current]) @ mode
    return {'voltage_V': float(np.max(np.abs(v-nw.full_voltage(solved) @ mode))),
            'signed_branch_current_A': float(np.max(np.abs(i-currents)))}


def check_derivatives(mesh, levels, modes):
    nw = mesh.network
    g,cap = mesh.electrical(levels)
    solved = nw.solve(g)
    full_v = nw.full_voltage(solved)
    dmax = dict(differential_V=0., signed_current_A=0., internal_current_A=0., utilization=0.)
    binding = mesh.bindings[0]
    p,m = nw.mappings[0][list(binding.ip.load_pairs[0])]
    u,w = nw.mappings[0][list(binding.ip.ends[0])]
    rows = (np.eye(1,len(full_v),p)-np.eye(1,len(full_v),m))[0]
    ip_current = np.zeros(len(full_v))
    ip_current[[u,w]] = [binding.ip.conductance[0],-binding.ip.conductance[0]]
    source_edge = next(i for i,e in enumerate(mesh.edges) if not mesh.via[i] and e.core and e.u in nw.fixed)
    edge_ids = [source_edge, int(np.flatnonzero(mesh.via)[3]),
                int(np.flatnonzero(~mesh.via & mesh.core)[len(mesh.edges)//4])]
    for edge in edge_ids:
        u,w = nw.ends[edge]
        vrow = np.zeros(len(full_v))
        vrow[[u,w]] = [1.,-1.]
        dg,dc = mesh.g_rate[edge],mesh.cap_rate[edge]
        step = 1e-4
        plus,minus = g.copy(),g.copy()
        plus[edge] += dg*step
        minus[edge] -= dg*step
        vplus = nw.full_voltage(nw.solve(plus))
        vminus = nw.full_voltage(nw.solve(minus))
        for mode in modes:
            volt = full_v @ mode
            vp,vm = vplus @ mode,vminus @ mode
            drop = vrow@volt
            for key, row, direct, difference in (
                ('differential_V', rows, 0., rows@(vp-vm)),
                ('signed_current_A', g[edge]*vrow, dg*drop, plus[edge]*(vrow@vp)-minus[edge]*(vrow@vm)),
                ('internal_current_A', ip_current, 0., ip_current@(vp-vm)),
                ('utilization', g[edge]/cap[edge]*vrow,
                 drop*(dg/cap[edge] - g[edge]*dc/cap[edge]**2),
                 plus[edge]*(vrow@vp)/(cap[edge]+dc*step)-minus[edge]*(vrow@vm)/(cap[edge]-dc*step)),
            ):
                adj = edge_derivative(nw,solved,volt,dg,edge,row,direct)
                dmax[key] = max(dmax[key],abs(adj-difference/(2*step)))
    return {'points': len(edge_ids)*len(modes), 'max_absolute_derivative_error': dmax}


def backward_condition(mesh, solved):
    """Estimate largest/smallest eigenvalue ratio of the grounded SPD conductance."""
    from scipy.sparse.linalg import eigsh
    grounded = solved.K[solved.free][:,solved.free]
    vector = np.sin(np.arange(len(solved.free))+1) + 1.5
    largest = eigsh(grounded,k=1,which='LA',v0=vector,return_eigenvectors=False)[0]
    smallest = eigsh(grounded,k=1,which='SA',v0=vector,return_eigenvectors=False)[0]
    return float(largest/smallest)
