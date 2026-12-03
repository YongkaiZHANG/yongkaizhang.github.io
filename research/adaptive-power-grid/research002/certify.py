"""A bounded contraction of internal inequality rows with checked dual witnesses."""

from fractions import Fraction

import numpy as np
from scipy.optimize import linprog


def exact(value):
    """Treat the stored binary coefficient as an exact rational."""
    return Fraction(float(value))


def certified_bound(A,b,f,lambdas,box):
    """Upper bound from a nonnegative dual plus a box bound on its residual."""
    multipliers = list(map(exact,lambdas))
    if min(multipliers,default=0) < 0:
        raise ValueError('Dual weight is negative')
    residual = [exact(v)-sum(weight*exact(c) for weight,c in zip(multipliers,column))
                for v,column in zip(f,A.T)]
    return (sum(weight*exact(value) for weight,value in zip(multipliers,b)) +
            sum(max(coef*exact(lo),coef*exact(hi)) for coef,(lo,hi) in zip(residual,box)))


def safety_rows(ip,model):
    """Return voltage and physical signed branch bounds on x=(vp,z)."""
    values,limits,labels = [],[],[]
    for a,b in ip.load_pairs:
        ai,qi = model.voltage_from_ports[b]-model.voltage_from_ports[a], (
            model.voltage_from_workload[b]-model.voltage_from_workload[a])
        values.append(np.r_[ai,qi[1:]])
        limits.append(-ip.voltage_floor-qi[0])
        labels.append(f'load_{a}_{b}')
    for j,(a,q) in enumerate(zip(model.current_from_ports,model.current_from_workload)):
        for sign in (1,-1):
            values.append(sign*np.r_[a,q[1:]])
            limits.append(ip.current_limit-sign*q[0])
            labels.append(f'branch_{j}_sign_{sign}')
    return np.asarray(values),np.asarray(limits),labels


def compress(ip,model,workload):
    """Keep all voltage rows permanently. Certify omitted current rows against that core."""
    if ip.ports != 4:
        raise ValueError('The stated compression domain uses four ports')
    F,h,labels = safety_rows(ip,model)
    box = np.asarray([[.97,1.00001]]*2 + [[-.00001,.03]]*2 + [[0.,1.]]*2)
    C = np.column_stack((np.zeros((len(workload.d),ip.ports)),workload.C))
    baseline = len(ip.load_pairs)
    A = np.vstack((C,F[:baseline]))
    b = np.r_[workload.d,h[:baseline]]
    if not linprog(np.zeros(F.shape[1]),A_ub=A,b_ub=b,bounds=box,method='highs').success:
        return {'status':'domain_check_failed','kept':list(range(len(h))),'certificates':[]}
    kept,certificates = list(range(baseline)),[]
    for j in range(baseline,len(h)):
        lp = linprog(-F[j],A_ub=A,b_ub=b,bounds=box,method='highs')
        if lp.success:
            dual = np.maximum(0,-lp.ineqlin.marginals)
            # Float LP only proposes a witness. Verify its rational bound against original rows.
            upper = certified_bound(A,b,F[j],dual,box)
            if upper <= exact(h[j])-Fraction(1,10**11):
                certificates.append({'omitted_index':j,'label':labels[j],'dual':dual.tolist(),
                                     'upper_bound_exact':str(upper)})
                continue
        kept.append(j)
    return {'status':'verified','domain_box':box.tolist(),'A':A.tolist(),'b':b.tolist(),
            'safety_rows':F.tolist(),'safety_limits':h.tolist(),'labels':labels,
            'domain_row_count':len(C),'kept':kept,'certificates':certificates}


def certified_decision(package, port_pair, workload):
    """Return the retained-row decision or None to request full recovery outside D."""
    if package['status'] != 'verified':
        return None
    samples = np.column_stack((workload.vertices @ port_pair.T,workload.vertices[:,1:]))
    box = np.asarray(package['domain_box'])
    # Port-voltage margin reserves headroom for the exact-solve tolerance.
    if np.any(samples[:,:4] < box[:4,0]+2e-10) or np.any(samples[:,:4] > box[:4,1]-2e-10):
        return None
    domain_count = package['domain_row_count']
    C = np.asarray(package['A'])[:domain_count,:]
    d = np.asarray(package['b'])[:domain_count]
    if np.any(samples@C.T > d):
        return None
    F,h = np.asarray(package['safety_rows']),np.asarray(package['safety_limits'])
    keep = package['kept']
    return bool(np.all(samples@F[keep].T <= h[keep]+1e-12))
