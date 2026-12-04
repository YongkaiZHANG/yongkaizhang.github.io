"""Frozen-layout solver comparisons, robust ECO checks, and tile preflight."""

import argparse
from dataclasses import asdict, replace
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import resource
from statistics import median
import subprocess
from time import perf_counter

import numpy as np
from threadpoolctl import threadpool_info

from research002.mesh import Mesh, Workload, load_fixture
from research002.reference import ngspice
from research002.search import evaluate, uniform_sweep
from .partition import Partition
from .safety import comparison
from .solver import Backend, Graph, System
from .tiles import Box, Grid, Instance, Pin, Template, Terminal, Transform, verify_templates

ROOT = Path(__file__).parent


def tile_fixture():
    config = json.loads((ROOT/'fixtures.json').read_text())
    if config['schema_version']!=1:
        raise ValueError('Unknown tile fixture version')
    grid = Grid(Box(*config['die']),config['dbu_um'],config['manufacturing_step'],tuple(config['origin']),
                config['pitch_um'])
    instances = []
    for ip in config['instances']:
        pins = tuple(Pin(p['name'],p['net'],p['layer'],Box(*p['box'])) for p in ip['pins'])
        if any(pin.net not in config['net_ids'] or pin.layer not in config['layers'] for pin in pins):
            raise ValueError('Unmapped port net or layer')
        instances.append(Instance(ip['name'],Box(*ip['footprint']),pins,
                                  Transform(ip['orientation'],*ip['offset']),ip['halo']))
    seam = config['seam_example']
    ports = tuple(Terminal(**p) for p in seam['ports'])
    templates = {tuple(seam['west_tile']):Template(east=ports),
                 tuple(seam['east_tile']):Template(west=ports)}
    deny = tuple((b['layer'],Box(*b['box'])) for b in config['blockages'])
    verify_templates(grid,templates,config['layers'],deny)
    return config,grid,instances,templates


def mesh_case(spec,case):
    mesh = Mesh(spec,case)
    nw = mesh.network
    size = nw.full_J.shape[1]
    sources = tuple((i,(voltage,)+(0.,)*(size-1)) for i,voltage in nw.fixed.items())
    system = System(Graph(nw.all_ends,tuple(map(tuple,nw.full_J)),sources))
    return mesh,system


def full_g(mesh,levels):
    return np.r_[mesh.electrical(levels)[0],mesh.network.ip_g]


def compare(sys,state,g,oracle):
    K,rhs = sys.stamp(g)
    stats = {'stamp_S':float(np.max(np.abs((state.K-K).data),initial=0.)),
             'rhs_A':float(np.max(np.abs(state.rhs-rhs))),
             'voltage_V':float(np.max(np.abs(state.voltage-oracle.voltage))),
             'current_A':float(np.max(np.abs(state.current-oracle.current))),
             'backward_error':state.diagnostics['residual']}
    for key,value in stats.items():
        limit = 1e-11 if key == 'backward_error' else 5e-10
        if value > limit:
            raise AssertionError((key,value))
    return stats


def trace(mesh,base,count,seed,style):
    rng = np.random.default_rng(seed)
    enabled = np.flatnonzero(mesh.core)
    dormant = np.flatnonzero(~mesh.core)
    state = base.copy()
    for trial in range(count):
        candidate = state.copy() if style=='sequential' else base.copy()
        changed = rng.choice(enabled,1 if trial%3 else 3,replace=False)
        for i in changed:
            candidate[i] = 2 if candidate[i]==3 else 3
        # Exercise an activation and, on the sequential stream, removal, using catalog corridors.
        if len(dormant) and trial%7 in (2,3):
            i = dormant[(trial//7)%len(dormant)]
            candidate[i] = 0 if candidate[i] else 3
        accept = style=='sequential' and (trial%4 != 0)
        yield candidate,accept
        if accept:
            state = candidate


def bench(mesh,sys,base,count,seed,repeats,style):
    candidates = list(trace(mesh,base,count,seed,style))
    oracle = Backend(sys,'superlu')
    refs = [oracle.propose(full_g(mesh,levels)) for levels,_ in candidates]
    results = {m:[] for m in Backend.METHODS}
    for repeat in range(repeats):
        order = list(results)
        order = order[repeat%len(order):]+order[:repeat%len(order)]
        for method in order:
            backend = Backend(sys,method)
            base_g = full_g(mesh,base)
            # One disposable warm-up, then charge initial incumbent construction.
            backend.propose(base_g)
            t = perf_counter()
            backend.commit(backend.propose(base_g))
            setup = perf_counter()-t
            samples = []
            for (levels,accepted),ref in zip(candidates,refs):
                g = full_g(mesh,levels)
                before = backend.incumbent
                t = perf_counter()
                state = backend.propose(g)
                if accepted:
                    backend.commit(state)
                elapsed = perf_counter()-t
                if not accepted:
                    assert backend.incumbent is before
                errors = compare(sys,state,g,ref)
                samples.append({'total_s':elapsed,'accepted':accepted,**state.diagnostics,'oracle':errors})
            results[method].append({'setup_s':setup,'samples':samples,
                 'end_to_end_solver_s':setup+sum(a['total_s'] for a in samples),
                 'incumbent_factor_nnz':Backend.factor_nnz(backend.incumbent)})
    return {'repeats':repeats,'candidate_count':count,'measurements':results,
            'catalog_trace':[[levels.tolist(),accepted] for levels,accepted in candidates]}


def partition_check(mesh,system,base,group_sizes):
    positions = [tuple(p) for p in mesh.points]
    for binding in mesh.bindings:
        positions.extend([tuple(mesh.points[binding.terminals[0]])]*(binding.ip.nodes-binding.ip.ports))
    params = [base, next(trace(mesh,base,1,996,'independent'))[0]]
    references = [Backend(system,'superlu').propose(full_g(mesh,p)) for p in params]
    rows = []
    for group in group_sizes:
        t = perf_counter()
        keys = [tuple(np.floor(np.asarray(p)/(8.88*group)).astype(int)) for p in positions]
        partition = Partition(system,keys,[p for a in mesh.bindings for p in a.terminals])
        setup = perf_counter()-t
        for method in ('superlu','cholmod'):
            timings = []
            for levels,ref in zip(params,references):
                g = full_g(mesh,levels)
                t = perf_counter()
                volts,currents,counts = partition.solve(g,method)
                timings.append(perf_counter()-t)
                vmax = float(np.abs(volts-ref.voltage).max())
                imax = float(np.abs(currents-ref.current).max())
                assert vmax<5e-10 and imax<5e-10
            rows.append({'physical_group_um':8.88*group,'setup_s':setup,'solver':method,
                         'samples_s':timings,'max_last_voltage_V':vmax,'max_last_current_A':imax,**counts})
    return rows


def verify_row(mesh,levels,result,vertices):
    c = mesh.electrical(levels)[1]
    n = len(c)
    edge = result.current[:n]@vertices.T
    exception = np.where(c[:,None]>0, np.abs(edge)-c[:,None], np.abs(edge))
    max_util = np.max(np.divide(np.abs(edge),c[:,None],out=np.zeros_like(edge),where=c[:,None]>0))
    worst_V = float('inf')
    rows = [float(exception.max())]
    for bind,mapping,current_slice in zip(mesh.bindings,mesh.network.mappings,mesh.network.ip_slices):
        for a,b in bind.ip.load_pairs:
            vals = (result.voltage[mapping[a]]-result.voltage[mapping[b]])@vertices.T
            rows.append(float(bind.ip.voltage_floor-vals.min()))
            worst_V = min(worst_V,float(vals.min()))
        vals = result.current[current_slice]@vertices.T
        rows.append(float(np.abs(vals).max()-bind.ip.current_limit))
    return {'feasible':all(x<=1e-10 for x in rows),'minimum_effective_V':worst_V,
            'peak_top_utilization':float(max_util)}


def eco(mesh,sys,base,vertices,budget_s,seed,limit):
    found = {}
    for method in Backend.METHODS:
        for clock in ('probe','wall'):
            start = perf_counter()
            solver = Backend(sys,method)
            best = base.copy()
            state = solver.propose(full_g(mesh,best))
            solver.commit(state)
            quality = verify_row(mesh,best,state,vertices)
            setup_s = perf_counter()-start
            count = accepted = invalid = 0
            elapsed_first = setup_s if quality['feasible'] else None
            random = np.random.default_rng(seed)
            candidates = np.flatnonzero(mesh.core)
            while count < (limit if clock=='probe' else 500) and (clock=='probe' or perf_counter()-start < budget_s):
                trial = best.copy()
                edge = int(random.choice(candidates))
                trial[edge] = 2 if trial[edge]==3 else 3
                count += 1
                trial_state = solver.propose(full_g(mesh,trial))
                verification = verify_row(mesh,trial,trial_state,vertices)
                rank = (not verification['feasible'],
                        mesh.cost(trial) if verification['feasible'] else -verification['minimum_effective_V'])
                rank_prev = (not quality['feasible'],
                             mesh.cost(best) if quality['feasible'] else -quality['minimum_effective_V'])
                if rank < rank_prev:
                    try:
                        mesh.verify_geometry(trial)
                    except ValueError:
                        invalid += 1
                        continue
                    accepted += 1
                    solver.commit(trial_state)
                    best, quality = trial,verification
                    if quality['feasible'] and elapsed_first is None:
                        elapsed_first = perf_counter()-start
            total = perf_counter()-start
            mesh.verify_geometry(best)
            exact = evaluate(mesh,best,vertices)
            assert exact.feasible==quality['feasible']
            found[f'{clock}_{method}'] = {'elapsed_s':total,'setup_s':setup_s,'probed':count,
                 'accepted':accepted,'invalid':invalid,'time_to_first_feasible_s':elapsed_first,
                 'final_levels':best.tolist(),'cost_equivalent_um2':exact.cost if exact.feasible else None,
                 **quality}
    return found


def environment():
    native = subprocess.run(['pkg-config','--modversion','CHOLMOD'],text=True,capture_output=True)
    suite = subprocess.run(['pkg-config','--modversion','SuiteSparse_config'],text=True,capture_output=True)
    linked = subprocess.run(['otool','-L',__import__('sksparse.cholmod',fromlist=['']).__file__],
                            text=True,capture_output=True,
                            env={**os.environ,'DEVELOPER_DIR':'/Library/Developer/CommandLineTools'}) if platform.system()=='Darwin' else None
    linux = subprocess.run(['dpkg-query','-W','libsuitesparse-dev','libcholmod5','ngspice'],
                           text=True,capture_output=True) if platform.system()=='Linux' else None
    cpu = subprocess.run(['sysctl','-n','machdep.cpu.brand_string'],text=True,capture_output=True) if linked else None
    return {'platform':platform.platform(),'hardware':platform.machine(),'cpus':os.cpu_count(),
            'python':platform.python_version(),'wrapper':version('scikit-sparse'),'numpy':np.__version__,
            'scipy':version('scipy'),'cholmod_pkg_config':native.stdout.strip() or None,
            'suitesparse_pkg_config':suite.stdout.strip() or None,
            'macos_linkage':linked.stdout.splitlines()[1:] if linked else None,
            'linux_native_packages':linux.stdout.splitlines() if linux else None,
            'cpu_model':cpu.stdout.strip() if cpu else None,
            'numpy_blas_build':np.show_config(mode='dicts').get('Build Dependencies',{}).get('blas'),
            'blas':[{k:v for k,v in item.items() if k!='filepath'} for item in threadpool_info()],
            'thread_env':{k:os.environ.get(k) for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS')},
            'ngspice':next(x.strip('* ') for x in subprocess.check_output(['ngspice','--version'],text=True)
                           .splitlines() if 'ngspice-' in x)}


def seam_circuit(grid,templates):
    """Two verified tile templates connected at individual net/layer/cross-section keys."""
    left,right = sorted(templates)
    seam = sorted(templates[left].east)
    n = len(seam)
    source_V = {'AVDD':1.,'AVSS':0.,'DVDD':1.1,'DVSS':0.}
    dc_A = {'AVDD':-.020,'AVSS':.020,'DVDD':-.012,'DVSS':.012}
    ink = {'AVDD':-.007,'AVSS':.007,'DVDD':.004,'DVSS':-.004}
    graph = Graph(tuple(edge for k in range(n) for edge in ((3*k,3*k+1),(3*k+1,3*k+2))),
                  tuple(row for p in seam for row in ((0.,0.),(0.,0.),(dc_A[p.net],ink[p.net]))),
                  tuple((3*k,(source_V[p.net],0.)) for k,p in enumerate(seam)))
    sys = System(graph)
    levels = np.tile([5.,4.],n)
    base = Backend(sys,'superlu').propose(levels)
    part = Partition(sys,[tile for _ in seam for tile in (left,right,right)],
                     [3*k+1 for k in range(n)])
    v,i,counts = part.solve(levels,'cholmod')
    expected = np.asarray([(source_V[p.net]+.45*dc_A[p.net],.45*ink[p.net]) for p in seam])
    assert np.max(np.abs(v[2::3]-expected))<1e-12
    return {'tile_pitch_dbu':grid.pitch,'separate_nets':[p.net for p in seam],
            'explicit_nodes':3*n,'unmerged_seam_nodes':n,'effective_V_by_net':v[2::3].tolist(),
            'max_flat_error_V':float(np.abs(v-base.voltage).max()),
            'max_flat_error_A':float(np.abs(i-base.current).max()),**counts}


def run(smoke=False):
    start=perf_counter()
    cfg,grid,ips,templates = tile_fixture()
    grid.allocate(ips)
    preflight=perf_counter()-start
    spec = load_fixture()
    workload = Workload(spec['workload'])
    result = {'schema_version':1,'environment':environment(),'tiles':{},'cases':[]}
    for pitch in ('4.44','8.88','17.76','35.52'):
        variant = replace(grid,pitch_um=pitch)
        result['tiles'][pitch] = {'pitch_dbu':variant.pitch,
                'allocations':[asdict(a)|{'tile_count':a.tile_count} for a in map(variant.fixed,ips)]}
    result['tiles']['one_time_manifest_preflight_s']=preflight
    result['tiles']['verified_seams'] = len(templates)//2
    result['tiles']['seam_circuit'] = seam_circuit(grid,templates)
    protocols = cfg['experiment']
    fixtures = spec['cases'][::2][:1] if smoke else spec['cases']
    for case in fixtures:
        mesh,sys = mesh_case(spec,case)
        baseline,_ = uniform_sweep(mesh,workload.vertices)
        base = baseline.levels
        count = 4 if smoke else protocols['probes']
        repeats = 1 if smoke else protocols['repeats']
        row = {'name':case['name'],'free_nodes':len(sys.free),'branch_count':len(sys.ends),
               'uniform_feasible':baseline.feasible,
               'traces':{key:bench(mesh,sys,base,count,protocols['stream_seed'],repeats,key)
                         for key in ('independent','sequential')},
               'partition':partition_check(mesh,sys,base,protocols['partition_groups_in_tiles'][:2]
                                           if smoke else protocols['partition_groups_in_tiles'])}
        if len(result['cases'])==0 or (not smoke and mesh.size==16):
            row['eco'] = eco(mesh,sys,base,workload.vertices,.035 if smoke else protocols['search_wall_budget_s'],
                             protocols['stream_seed'],4 if smoke else protocols['probes'])
            exact = Backend(sys,'cholmod_update')
            exact.commit(exact.propose(full_g(mesh,base)))
            tests = [base,next(trace(mesh,base,1,2301,'sequential'))[0]]
            row['ngspice'] = []
            for candidate in tests:
                state = exact.propose(full_g(mesh,candidate))
                mode = workload.vertices[-1]
                volts,currents = ngspice(mesh,candidate,mode)
                v = float(np.abs(volts-state.voltage@mode).max())
                i = float(np.abs(currents-state.current@mode).max())
                assert v<1e-9 and i<1e-9
                row['ngspice'].append({'z':mode[1:].tolist(),'maximum_voltage_V':v,'maximum_current_A':i})
        if len(result['cases'])==0:
            bind=mesh.bindings[0]
            levels=[base,*[v for v,_ in trace(mesh,base,8,211,'independent')]]
            arrays=[exact.propose(full_g(mesh,level)).voltage[list(bind.terminals)] for level in levels]
            row['certificate']=comparison(bind.ip,workload,arrays)
            J=sys.J*1.1
            g=full_g(mesh,base)
            t=perf_counter()
            recovery=exact.solve_load_edit(J)
            warm=perf_counter()-t
            t=perf_counter()
            new=System(replace(sys.graph,injections=tuple(map(tuple,J))))
            fresh=Backend(new,'cholmod_fresh').propose(g)
            cold=perf_counter()-t
            err=float(np.abs(recovery[0]-fresh.voltage).max())
            assert err<5e-10
            row['load_only_eco']={'reused_factor_s':warm,'fresh_graph_and_factor_s':cold,'voltage_error_V':err}
        if case['name']=='mesh8-seed19':
            old=json.loads((ROOT.parent/'research002'/'results.json').read_text())
            historical=next(c for c in old['cases'] if c['name']==case['name'])
            replay=base.copy()
            for method in ('adjoint','topology'):
                for edit in historical[method]['history'][1:]:
                    assert replay[edit['edge']]==edit['before']
                    replay[edit['edge']]=edit['after']
            final=evaluate(mesh,replay,workload.vertices,geometry=True)
            observed=final.record(workload.vertices)['minimum_internal_differential_V']
            target=historical['topology']['minimum_internal_differential_V']
            assert abs(observed-target)<5e-10
            row['historical_seed19_guardband']={'margin_V':observed-spec['ip']['load_budget_V'],
                'passes':[observed>=spec['ip']['load_budget_V']+v for v in protocols['guardbands_V']]}
        if baseline.feasible:
            row['guardband_sweep'] = [{'extra_V':v,'voltage_budget_pass':baseline.record(
                    workload.vertices)['minimum_internal_differential_V']>=spec['ip']['load_budget_V']+v}
                                      for v in protocols['guardbands_V']]
        result['cases'].append(row)
        print('Completed',case['name'],flush=True)
    if not smoke:
        deeper = {**spec,'ip':{**spec['ip'],'internal_nodes_per_rail':21}}
        case=spec['cases'][0]
        mesh,sys=mesh_case(deeper,case)
        base=mesh.uniform(3,3)
        result['larger_ip_same_external_mesh']={'free_nodes':len(sys.free),'branch_count':len(sys.ends),
            'ports_per_ip':4,'interior_nodes_per_ip':42,
            'partition':partition_check(mesh,sys,base,protocols['partition_groups_in_tiles']),
            'trace':bench(mesh,sys,base,8,protocols['stream_seed'],protocols['repeats'],'sequential')}
    result['process_peak_rss_bytes'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if platform.system()=='Darwin' else 1024)
    result['provenance_sha256'] = {str(p.relative_to(ROOT.parent)):hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in [*(ROOT/name for name in ('__init__.py','solver.py','tiles.py','partition.py','safety.py','benchmark.py',
                                                                       'fixtures.json','requirements.txt')),
                                        *(ROOT.parent/'research002'/name for name in
                                          ('fixtures.json','mesh.py','circuit.py','reference.py','search.py','certify.py','results.json'))]}
    return result


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--smoke',action='store_true')
    args.add_argument('--output',type=Path,required=True)
    opts = args.parse_args()
    opts.output.write_text(json.dumps(run(opts.smoke),allow_nan=False,separators=(',',':'))+'\n')
