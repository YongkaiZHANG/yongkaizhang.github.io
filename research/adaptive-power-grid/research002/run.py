"""Reproduce the fixed-topology, topology-edit, and contract experiments."""

import argparse
import hashlib
from dataclasses import replace
from itertools import product
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
from time import perf_counter

import numpy as np
import scipy

from .certify import certified_decision, compress
from .circuit import Contract, Network, assemble_ports
from .mesh import Mesh, Workload, load_fixture
from .reference import backward_condition, check_derivatives, spice_errors
from .search import evaluate, optimize, uniform_sweep


def sparse_bytes(matrix):
    return sum(a.nbytes for a in (matrix.data,matrix.indices,matrix.indptr))


def difference(flat, reduced):
    v = [flat.voltage-reduced.voltage, *(a-b for a,b in zip(flat.ip_voltage,reduced.ip_voltage))]
    i = [flat.edge_current-reduced.edge_current, *(a-b for a,b in zip(flat.ip_current,reduced.ip_current))]
    return max(float(np.max(np.abs(x))) for x in v), max(float(np.max(np.abs(x))) for x in i)


def scaling(mesh, base_levels, count, repeats=3):
    nw = mesh.network
    top = Network(nw.nodes,nw.ends,nw.fixed,[])
    port_maps = [b.terminals for b in mesh.bindings]
    rng = np.random.default_rng(mesh.case['seed']+200)
    edits = rng.choice(np.flatnonzero(mesh.core),count,replace=False)
    parameters = [base_levels]
    for i in edits:
        choice = base_levels.copy()
        choice[i] = 2 if choice[i] == 3 else choice[i]+1
        parameters.append(choice)
    v_err = i_err = 0.
    records = []
    for repeat in range(repeats):
        start = perf_counter()
        exported = [c.export() for c in nw.compile()]
        parsed = [Contract.from_export(model,binding.ip.fingerprint()) for model,binding in zip(exported,mesh.bindings)]
        setup = assemble_ports(top.nodes,zip(port_maps,parsed))
        prepare_ms = (perf_counter()-start)*1000
        times = {key:[] for key in ('flat','cached_contract','fresh_contract')}
        for k,levels in enumerate(parameters):
            g,_ = mesh.electrical(levels)
            methods = list(times)
            pivot = (k+repeat)%len(methods)
            methods = methods[pivot:]+methods[:pivot]
            answers = {}
            for name in methods:
                start = perf_counter()
                if name == 'flat':
                    solved = nw.solve(g)
                elif name == 'cached_contract':
                    solved = top.solve(g,setup)
                else:
                    rebuilt = assemble_ports(top.nodes,zip(port_maps,nw.compile()))
                    solved = top.solve(g,rebuilt)
                times[name].append((perf_counter()-start)*1000)
                answers[name] = solved
            ev,ei = difference(answers['flat'],answers['cached_contract'])
            v_err,i_err = max(v_err,ev),max(i_err,ei)
            assert ev < 2e-10 and ei < 2e-10,(ev,ei)
        records.append({'contract_prepare_ms':prepare_ms,'samples_ms':times,
                        'total_ms':{key:sum(value) + (prepare_ms if key=='cached_contract' else 0)
                                    for key,value in times.items()}})
    alloc = {}
    for key in ('flat','cached_contract'):
        solved = answers[key]
        alloc[key] = {'unknowns':len(solved.free),'matrix_nnz':solved.K.nnz,
                      'factor_nnz':solved.lu.L.nnz+solved.lu.U.nnz,
                      'matrix_and_factor_bytes':sparse_bytes(solved.K)+sparse_bytes(solved.lu.L)+sparse_bytes(solved.lu.U)}
    coefficient_bytes = sum(array.nbytes for c in parsed for array in vars(c).values() if isinstance(array,np.ndarray))
    typical = {key:median(value for row in records for value in row['samples_ms'][key]) for key in times}
    prepare = median(row['contract_prepare_ms'] for row in records)
    gain_ms = typical['flat']-typical['cached_contract']
    return {'candidate_maps':len(parameters), 'reruns':records,'contract_prepare_ms':prepare,
            'median_ms':typical,
            'estimated_break_even_solves':None if gain_ms <= 0 else int(np.ceil(prepare/gain_ms)),
            'measured_total_ms': {key:median(row['total_ms'][key] for row in records) for key in times},
            'contract_coefficients_bytes':coefficient_bytes, 'allocation':alloc,
            'maximum_voltage_error_V_per_affine_column':v_err,
            'maximum_current_error_A_per_affine_column':i_err}


def lp_checks(state, workload):
    worst_per_row = state.values.max(axis=1)
    rng = np.random.default_rng(92)
    choice = set(np.argsort(-worst_per_row)[:12])
    choice.update(rng.choice(len(state.labels),min(24,len(state.labels)),replace=False))
    choice.update(next(i for i,row in enumerate(state.labels) if row[0]==key)
                  for key in ('differential','external','internal_current'))
    errors = []
    for index in sorted(choice):
        limit,witness = workload.maximize_lp(state.coefficients[index])
        assert np.all(workload.C@witness <= workload.d+1e-8)
        assert abs(state.coefficients[index]@np.r_[1.,witness]-limit) < 1e-10
        errors.append(abs(limit-worst_per_row[index]))
    assert max(errors) < 1e-9
    return {'checked_rows':len(choice),'maximum_normalized_error':max(errors)}


def abstraction(mesh,levels,workloads,nominal):
    nw = mesh.network
    g,_ = mesh.electrical(levels)
    exact = nw.solve(g)
    contracts = nw.compile()
    top = Network(nw.nodes,nw.ends,nw.fixed,[])
    result = {}
    for key in ('equal_split_total','frozen_port_current'):
        prepared_models = []
        for binding,contract in zip(mesh.bindings,contracts):
            ports = exact.voltage[list(binding.terminals)] @ nominal
            q = contract.S @ ports + contract.eta @ nominal
            if key == 'equal_split_total':
                q = np.r_[np.repeat(q[:2].sum()/2,2),np.repeat(q[2:].sum()/2,2)]
            eta = np.column_stack((q,np.zeros((4,2))))
            prepared_models.append((binding.terminals,replace(contract,S=np.zeros_like(contract.S),eta=eta)))
        approx = top.solve(g,assemble_ports(top.nodes,prepared_models))
        result[key] = {'worst_top_voltage_error_V': float(np.abs((approx.voltage-exact.voltage)@workloads.T).max()),
                       'worst_external_current_error_A': float(np.abs((approx.edge_current-exact.edge_current)@workloads.T).max()),
                       'worst_recovered_internal_differential_error_V': max(float(np.abs(
                           ((estimate[a]-estimate[b])-(real[a]-real[b])) @ workloads.T).max())
                           for estimate,real,binding in zip(approx.ip_voltage,exact.ip_voltage,mesh.bindings)
                           for a,b in binding.ip.load_pairs)}
    return result


def tiny_exhaustive(mesh, levels, workloads, n):
    base = evaluate(mesh,levels,workloads)
    pressure = np.abs(base.currents @ workloads.T).max(axis=1)
    candidates = np.flatnonzero(mesh.core)[np.argsort(-pressure[mesh.core],kind='stable')[:n]]
    best = None
    legal = feasible = 0
    for changes in product(range(1,4),repeat=n):
        design = levels.copy()
        design[candidates] = changes
        try:
            state = evaluate(mesh,design,workloads,geometry=True)
        except ValueError:
            continue
        legal += 1
        if state.feasible:
            feasible += 1
            if best is None or state.cost < best.cost:
                best = state
    return {'baseline_cost_equivalent_um2':base.cost,'catalog_edge_ids':candidates.tolist(),
            'candidates':3**n,'legal':legal,'feasible_count':feasible,
            'best': None if best is None else best.record(workloads),
            'best_levels_on_catalog':None if best is None else best.levels[candidates].tolist()}


def model_snapshot(state, workload):
    k,vertex = np.unravel_index(state.values.argmax(),state.values.shape)
    del k
    mode = workload.vertices[vertex]
    mesh,state_levels = state.mesh,state.levels
    wires,cuts = mesh.shapes(state_levels)
    return {'witness_z':mode[1:].tolist(), 'nodes':mesh.nodes,'node_xy_um':mesh.points.tolist(),
            'voltage_V':(state.solved.voltage @ mode).tolist(),
            'edge_current_A':(state.solved.edge_current @ mode).tolist(),
            'edge_capacity_A':mesh.electrical(state_levels)[1].tolist(),
            'edges':[vars(e) for e in mesh.edges],'levels':state_levels.tolist(),
            'wire_shapes':[vars(x) for x in wires],'via_cuts':[vars(x) for x in cuts],
            'blocked_cells':sorted(mesh.blocked),
            'sources':[{'node':i,'voltage_V':v} for i,v in mesh.network.fixed.items()],
            'ips':[{'name':a.label,'ports':a.terminals} for a in mesh.bindings]}


def stress_cases(spec,case,levels,workload):
    output = {}
    for key, changed_spec, changed_case, kwargs in (
        ('held_out_demand',spec,case,{'load_factor':spec['workload']['held_out_multiplier']}),
        ('limited_return_sources',spec,{**case,'vss_sources':[[0,0]]},{}),
        ('via_bottleneck',spec,case,{'via_factor':.35}),
        ('overconstrained_ip', {**spec,'ip':{**spec['ip'],'branch_capacity_A':.001}},case,{}),
    ):
        mesh = Mesh(changed_spec,changed_case,**kwargs)
        state = evaluate(mesh,levels,workload.vertices,geometry=True)
        output[key] = state.record(workload.vertices)
        if key == 'overconstrained_ip':
            # Branch-current cut at one internal load node gives a necessary condition.
            ip = mesh.bindings[0].ip
            p,_ = ip.load_pairs[0]
            max_export = sum(p in edge for edge in ip.ends)*ip.current_limit
            demand = -np.asarray(ip.injections)[p] @ workload.nominal
            assert demand > max_export
            output[key]['infeasibility_certificate'] = {'nominal_demand_A':demand,'incident_capacity_A':max_export}
    mesh = Mesh(spec,case)
    port = mesh.bindings[0].terminals[0]
    isolated = levels.copy()
    for i,edge in enumerate(mesh.edges):
        if port in (edge.u,edge.v):
            isolated[i] = 0
    try:
        mesh.verify_geometry(isolated)
    except ValueError as exc:
        output['disconnected_geometry'] = {'rejected':True,'reason':str(exc)}
    else:
        raise AssertionError('Geometry checker accepted an isolated port')
    return output


def run(smoke=False):
    spec = load_fixture()
    workload = Workload(spec['workload'])
    results = {'schema_version':1,'environment':{'python':platform.python_version(),'numpy':np.__version__,
                'scipy':scipy.__version__,'platform':platform.platform(),
                'openblas_num_threads':os.environ.get('OPENBLAS_NUM_THREADS'),
                'ngspice':next(line.strip('* ') for line in subprocess.check_output(
                    ['ngspice','--version'],text=True).splitlines() if 'ngspice-' in line)},
                'workload_vertices':workload.vertices[:,1:].tolist(),'cases':[]}
    cfg = spec['search']
    for k,case in enumerate(spec['cases'][:1] if smoke else spec['cases']):
        mesh = Mesh(spec,case)
        u, sweep = uniform_sweep(mesh,workload.vertices)
        mesh.verify_geometry(u.levels)
        row = {'name':case['name'],'size':mesh.size,'split':case['split'],'seed':case['seed'],
               'grid_nodes':len(mesh.nodes),'catalog_edges':len(mesh.edges),'ip_count':len(mesh.bindings),
               'uniform':{**sweep,**u.record(workload.vertices)},'condition_estimate':backward_condition(mesh,u.solved),
               'scaling':scaling(mesh,u.levels,3 if smoke else 24,repeats=1 if smoke else 3),'lp':lp_checks(u,workload),
               'uniform_residual':mesh.network.residual(u.solved,mesh.electrical(u.levels)[0],workload.vertices)}
        assert row['uniform_residual']['scaled_kcl'] < 1e-9
        if k == 0 or (not smoke and k < 3):
            limit = 12 if smoke else cfg['trial_budget']
            for method in ('current','hotspot','adjoint'):
                final,detail = optimize(u,workload.vertices,method,limit,cfg['shortlist'])
                row[method] = {**detail,**final.record(workload.vertices),'geometry':final.geometry}
            top,detail = optimize(final,workload.vertices,'adjoint',12 if smoke else cfg['topology_trial_budget'],
                                  cfg['shortlist'],topology=True)
            row['topology'] = {**detail,**top.record(workload.vertices),'geometry':top.geometry}
            if not smoke:
                control, sizing = optimize(final,workload.vertices,'adjoint',cfg['topology_trial_budget'],
                                           cfg['shortlist'])
                row['extra_sizing_control'] = {**sizing,**control.record(workload.vertices),'geometry':control.geometry}
            if k == 0:
                ri = (workload.nominal,workload.vertices[-1],workload.vertices[1])
                row['ngspice'] = [{'z':mode[1:].tolist(),**spice_errors(mesh,state.levels,mode)}
                                  for state in (u,top) for mode in ri]
                assert max(x['voltage_V'] for x in row['ngspice']) < 1e-9
                assert max(x['signed_branch_current_A'] for x in row['ngspice']) < 1e-9
                row['derivatives'] = [check_derivatives(mesh,state.levels,ri) for state in (u,final)]
                assert max(max(x['max_absolute_derivative_error'].values()) for x in row['derivatives']) < 1e-7
                row['abstraction'] = abstraction(mesh,top.levels,workload.vertices,workload.nominal)
                row['adversarial'] = stress_cases(spec,case,top.levels,workload)
                row['tiny_enumeration'] = tiny_exhaustive(mesh,u.levels,workload.vertices,2 if smoke else cfg['tiny_catalog_count'])
                nominal_domain = workload.nominal[None,:]
                best, _ = uniform_sweep(mesh,nominal_domain)
                nom, _ = optimize(best,nominal_domain,'adjoint',limit,cfg['shortlist'])
                row['nominal_recheck'] = {'nominal':nom.record(nominal_domain),
                    'robust':evaluate(mesh,nom.levels,workload.vertices).record(workload.vertices)}
                row['reinforcement'] = reinforcement(mesh,u,workload,limit,cfg['shortlist'])
                binding = mesh.bindings[0]
                model = mesh.network.compile()[0]
                start = perf_counter()
                certificate = compress(binding.ip,model,workload)
                compile_ms = (perf_counter()-start)*1000
                outcomes = []
                for state in (u,final,top):
                    row_values = state.solved.voltage[list(binding.terminals)]
                    decision = certified_decision(certificate,row_values,workload)
                    exact = all((state.values[i] <= 0).all() for i,label in enumerate(state.labels)
                                if label[0] != 'external' and label[1] == 0)
                    assert decision is None or decision == exact
                    outcomes.append({'decision':decision,'full_safety':exact})
                outside = u.solved.voltage[list(binding.terminals)].copy()
                outside[0,0] += .2
                assert certified_decision(certificate,outside,workload) is None
                row['compression'] = {'observed':outcomes,'kept_rows':len(certificate['kept']),
                                      'certified_omissions':len(certificate['certificates']),
                                      'compile_ms':compile_ms,'outside_domain_returns_full_check':True}
                if not smoke:
                    results['certificate_package'] = certificate
                    results['exemplar'] = {'before':model_snapshot(u,workload),'after':model_snapshot(top,workload)}
                    nw = mesh.network
                    results['example_contract_package'] = {'schema_version':1,
                        'port_order':spec['ip']['port_order'],'ip_spec':mesh.bindings[0].ip.descriptor(),
                        'contract':nw.compile()[0].export()}
        results['cases'].append(row)
        print(f"Completed {row['name']} on {row['grid_nodes']} grid nodes",flush=True)
    if not smoke:
        case = {**spec['cases'][2],'taps_per_rail':6}
        dense = Mesh(spec,case)
        results['higher_port_count'] = {'ports_per_ip':12,'case':case['name'],
            **scaling(dense,dense.uniform(3,3),24)}
        print('Completed twelve-port comparison',flush=True)
    return results


def reinforcement(mesh,uniform,workload,limit,shortlist):
    levels = uniform.levels.copy()
    stress = np.abs(uniform.currents@workload.vertices.T).max(axis=1)
    edge = int(np.argmax(np.where(mesh.via,stress,-1)))
    levels[edge] = 1
    base = evaluate(mesh,levels,workload.vertices)
    output = {'stressed_edge':edge,'initial':base.record(workload.vertices)}
    for method in ('current','hotspot','adjoint'):
        final,detail = optimize(base,workload.vertices,method,limit,shortlist)
        output[method] = {**detail,**final.record(workload.vertices)}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    report = run(args.smoke)
    source = Path(__file__).parent
    filenames = ('__init__.py','circuit.py','mesh.py','search.py','reference.py','certify.py',
                 'run.py','fixtures.json','requirements.txt')
    report['input_sha256'] = {name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in filenames}
    args.output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
