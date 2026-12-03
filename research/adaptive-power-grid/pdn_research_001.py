"""Synthetic DC PDN experiment: discrete sizing, exact port reduction, sensitivity.
Run: python pdn_research_001.py  (requires numpy)
All technology values are hypothetical; ideal VSS, no physical DRC or vias.
"""
import itertools
import json
import numpy as np

L = np.array([100., 200.]) # um
RS = .02 # ohm/square
LOAD = .060 # A
EM_PER_WIDTH = .004 # A/um
BUDGET = .020 # V, at internal load
SCENARIOS = {'A': np.array([.05, .35]), 'B': np.array([.35, .05])}

def matrices(w, r):
    g = np.r_[np.asarray(w) / (RS * L), 1 / r]
    B = np.array([[1,0,1,0],[0,1,0,1],[0,0,-1,-1]],dtype=float)
    G = (B*g) @ B.T
    b = np.array([0.,0.,LOAD])
    return G,b

def solve(w,r):
    G,b=matrices(w,r)
    v=np.linalg.solve(G,b)
    c=v[:2]*np.asarray(w)/(RS*L)
    return v,c,np.max(np.abs(G@v-b))

def reduced(w,r):
    G,b=matrices(w,r)
    S=G[:2,:2]-G[:2,2:]@np.linalg.solve(G[2:,2:],G[2:,:2])
    q=b[:2]-G[:2,2:]@np.linalg.solve(G[2:,2:],b[2:])
    p=np.linalg.solve(S,q)
    i=np.linalg.solve(G[2:,2:],b[2:]-G[2:,:2]@p)
    return np.r_[p,i]

def analytic(w,r):
    path=RS*L/np.asarray(w)+r
    drop=LOAD/(1/path).sum()
    return drop,drop/path

def feasible(w,rs):
    return all(d<=BUDGET+1e-12 and np.all(c<=EM_PER_WIDTH*np.asarray(w)+1e-12)
               for d,c in (analytic(w,r) for r in rs))

def area(w):return float(L@w)

def main():
    widths=list(itertools.product(range(1,41),repeat=2))
    a,b=SCENARIOS.values()
    # Equal fixed current assumption uses terminal budget, with no internal load prediction.
    equal=min((w for w in widths if np.all(LOAD/2*RS*L/np.asarray(w)<=BUDGET) and np.all(LOAD/2<=EM_PER_WIDTH*np.asarray(w))),key=lambda w:(area(w),w))
    uniform=next((x,x) for x in range(1,41) if feasible((x,x),[a,b]))
    nominal=min((w for w in widths if feasible(w,[a])),key=lambda w:(area(w),w))
    robust=min((w for w in widths if feasible(w,[a,b])),key=lambda w:(area(w),w))
    max_reduction_error=max_analytic_error=max_residual=0.
    for w in widths:
        for r in (a,b):
            v,c,res=solve(w,r); d,ic=analytic(w,r)
            max_reduction_error=max(max_reduction_error,float(np.max(np.abs(v-reduced(w,r)))))
            max_analytic_error=max(max_analytic_error,float(abs(v[-1]-d)),float(np.max(np.abs(c-ic))))
            max_residual=max(max_residual,float(res))
    assert max_reduction_error<1e-12 and max_analytic_error<1e-12 and max_residual<1e-12
    results={}
    for name,w in [('equal_current',equal),('uniform_robust',uniform),('nominal_optimum',nominal),('two_scenario_optimum',robust)]:
        results[name]={'width_um':w,'area_um2':area(w),'scenarios':{}}
        for key,r in SCENARIOS.items():
            v,c,res=solve(w,r);u=c/(EM_PER_WIDTH*np.asarray(w))
            results[name]['scenarios'][key]={'port_drop_mV':(1000*v[:2]).tolist(),'internal_drop_mV':float(1000*v[-1]),'branch_current_mA':(1000*c).tolist(),'EM_utilization':u.tolist(),'pass':bool(feasible(w,[r]))}
    # Adjoint derivative at robust solution, scenario A, internal drop objective.
    w=np.array(robust,dtype=float); G,bv=matrices(w,a);v=np.linalg.solve(G,bv)
    adj=np.linalg.solve(G.T,np.array([0.,0.,1.]))
    grad=-adj[:2]*v[:2]/(RS*L)
    fd=[];h=1e-4
    for k in range(2):
        delta=np.zeros(2);delta[k]=h
        fd.append((solve(w+delta,a)[0][-1]-solve(w-delta,a)[0][-1])/(2*h))
    err=float(np.max(np.abs(grad-fd)));assert err<1e-10
    print(json.dumps({'designs':results,'width_candidates':len(widths),'network_checks':len(widths)*2,'max_reduction_voltage_error_V':max_reduction_error,'max_analytic_error_V_or_A':max_analytic_error,'max_KCL_residual_A':max_residual,'adjoint_V_per_um':grad.tolist(),'finite_difference_V_per_um':fd,'gradient_error_V_per_um':err},indent=2))

if __name__=='__main__':main()
