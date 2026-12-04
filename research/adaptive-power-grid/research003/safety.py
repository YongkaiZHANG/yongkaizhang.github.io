"""Checked optional retained-row verification using Research 002 certificates."""

from fractions import Fraction
from time import perf_counter

import numpy as np

from research002.certify import certified_bound, compress, safety_rows
from research002.circuit import compile_ip


class SafetyVerifier:
    def __init__(self,ip,workload,package,expected_revision):
        self.model = compile_ip(ip)
        self.port_count = ip.ports
        self.F,self.h,labels = safety_rows(ip,self.model)
        vertices = np.asarray(workload.vertices, dtype=float)
        if (vertices.ndim != 2 or not len(vertices) or vertices.shape[1] != self.F.shape[1] - ip.ports + 1 or
            not np.isfinite(vertices).all() or not np.all(vertices[:, 0] == 1)):
            raise ValueError('Expected finite required workload vertices with a constant column')
        self.vertices = vertices.copy()
        self.required_workloads = frozenset(map(tuple, vertices[:, 1:]))
        self.retained = None
        try:
            if self.model.fingerprint!=expected_revision or package['status']!='verified':
                raise ValueError('Unexpected IP revision or package status')
            self.box = np.asarray(package['domain_box'],dtype=float)
            valid_box = self.box.shape==(6,2) and np.isfinite(self.box).all() and np.all(self.box[:,0]<=self.box[:,1])
            if not valid_box or ip.ports!=4:
                raise ValueError('Malformed certified domain')
            self.C = np.column_stack((np.zeros((len(workload.d),ip.ports)),workload.C))
            self.d = workload.d
            base=len(ip.load_pairs)
            A = np.vstack((self.C,self.F[:base]))
            b = np.r_[self.d,self.h[:base]]
            for key,expected in (('A',A),('b',b),('safety_rows',self.F),('safety_limits',self.h)):
                if not np.array_equal(expected,package[key]):
                    raise ValueError('Certificate coefficient or domain mismatch')
            keep=package['kept']
            missing={row['omitted_index']:row for row in package['certificates']}
            if (len(set(keep))!=len(keep) or len(missing)!=len(package['certificates']) or
                set(keep)&set(missing) or set(keep)|set(missing)!=set(range(len(self.h))) or
                not set(range(base))<=set(keep) or package['labels']!=labels):
                raise ValueError('Malformed retained/omitted rows')
            for i,row in missing.items():
                dual=np.asarray(row['dual'])
                if dual.shape!=b.shape or not np.isfinite(dual).all():
                    raise ValueError('Malformed dual')
                upper=certified_bound(A,b,self.F[i],dual,self.box)
                if upper!=Fraction(row['upper_bound_exact']) or upper>Fraction(float(self.h[i]))-Fraction(1,10**11):
                    raise ValueError('Invalid upper bound')
            self.retained=(self.F[keep],self.h[keep])
            self.status='verified'
        except (ValueError,TypeError,KeyError,IndexError):
            self.status='invalid_certificate'

    def _checked_samples(self, samples):
        if np.iscomplexobj(samples):
            raise ValueError('Expected real samples')
        samples = np.asarray(samples, dtype=float)
        if (samples.ndim != 2 or not len(samples) or samples.shape[1] != self.F.shape[1] or
            not np.isfinite(samples).all()):
            raise ValueError('Expected nonempty, finite port and workload samples of the required width')
        if not self.required_workloads.issubset(map(tuple, samples[:, self.port_count:])):
            raise ValueError('Samples omit a required workload vertex')
        return samples

    def _full(self, samples):
        return bool(np.all(samples@self.F.T<=self.h))

    def full(self,samples):
        return self._full(self._checked_samples(samples))

    def test(self,samples):
        samples = self._checked_samples(samples)
        if self.retained is None:
            return self._full(samples),'invalid_certificate'
        if (np.any(samples[:,:4]<self.box[:4,0]+2e-10) or np.any(samples[:,:4]>self.box[:4,1]-2e-10) or
            np.any(samples[:,4:]<self.box[4:,0]) or np.any(samples[:,4:]>self.box[4:,1]) or
            np.any(samples@self.C.T>self.d)):
            return self._full(samples),'outside_domain'
        A,b=self.retained
        return bool(np.all(samples@A.T<=b)),'retained'

    def samples(self,affine_ports):
        z=self.vertices
        if np.iscomplexobj(affine_ports):
            raise ValueError('Expected real affine port coefficients')
        affine_ports = np.asarray(affine_ports, dtype=float)
        if affine_ports.shape != (self.port_count, z.shape[1]) or not np.isfinite(affine_ports).all():
            raise ValueError('Expected finite affine port coefficients of the required shape')
        return self._checked_samples(np.column_stack((z@affine_ports.T,z[:,1:])))


def comparison(ip,workload,port_columns):
    start=perf_counter()
    model=compile_ip(ip)
    package=compress(ip,model,workload)
    verifier=SafetyVerifier(ip,workload,package,model.fingerprint)
    setup=perf_counter()-start
    if verifier.retained is None:
        raise AssertionError('Expected generated certificate to validate')
    samples=[verifier.samples(v) for v in port_columns]
    outside=samples[0].copy()
    outside[0,0]+=.2
    assert verifier.test(outside)[1]=='outside_domain'
    tampered={**package,'b':[1e6,*package['b'][1:]]}
    assert SafetyVerifier(ip,workload,tampered,model.fingerprint).test(samples[0])[1]=='invalid_certificate'
    assert SafetyVerifier(ip,workload,package,'stale').test(samples[0])[1]=='invalid_certificate'
    samples.append(outside)
    timed=[]
    for repeat in range(3):
        t=perf_counter()
        values=[verifier.full(s) for s in samples]
        full=perf_counter()-t
        t=perf_counter()
        predictions=[verifier.test(s) for s in samples]
        retained=perf_counter()-t
        assert values==[p for p,_ in predictions]
        timed.append({'full_s':full,'retained_s':retained})
    F,h=verifier.retained
    return {'preprocessing_s':setup,'total_rows':len(verifier.h),'retained_rows':len(h),
            'full_row_bytes':verifier.F.nbytes+verifier.h.nbytes,
            'retained_row_bytes':F.nbytes+h.nbytes,'streams':timed,
            'paths':[p for _,p in predictions],'decisions':values,
            'false_passes':0,'false_rejects':0}
