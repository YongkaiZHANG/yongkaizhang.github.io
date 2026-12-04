"""Generate and score only the requested local physical edits."""

from dataclasses import dataclass
from fractions import Fraction
from time import perf_counter

import numpy as np

from research003.solver import Backend, System

from .fixture import DERATING, PROFILE, VIA_AMP, validate
from .network import adjoint, extract, metrics, model
from .physical import layout


BUDGET = 26
WALL_SECONDS = 12.0


@dataclass
class Reading:
    widths: tuple[int,...]
    physical: object
    network: object
    graph: object
    backend: Backend
    state: object
    rows: np.ndarray
    delivered: np.ndarray
    margin: np.ndarray
    utilization: np.ndarray

    @property
    def feasible(self):
        return bool(self.margin.min()>=0 and self.utilization.max()<=1)

    @property
    def merit(self):
        if self.feasible:
            return (0.,self.physical.area)
        return (max(0.,-float(self.margin.min()))*25 + max(0.,float(self.utilization.max())-1),0)


class Evaluator:
    def __init__(self,fixture):
        start=perf_counter()
        validate(fixture)
        self.fixture=fixture
        self.catalog=tuple(tuple(PROFILE.widths(s.layer)) for s in fixture.strips)
        self.base=tuple(levels[0] if i<len(fixture.mandatory) else 0 for i,levels in enumerate(self.catalog))
        self.incumbent=None
        self.cache={}
        self.history=[]
        self.entries={}
        self.solves=0
        self.adjoints=0
        self.hits=0
        self.preprocess_s=perf_counter()-start
        self.started=start

    def exhausted(self):
        return len(self.history)>=BUDGET or perf_counter()-self.started>=WALL_SECONDS

    def observe(self,widths,edit):
        if widths in self.cache:
            self.hits+=1
            return self.cache[widths]
        if self.exhausted():
            return None
        row=dict(edit=edit,accepted=False)
        self.history.append(row)
        self.entries[widths]=row
        try:
            physical=layout(self.fixture,widths)
            network=extract(self.fixture,physical)
            graph, g, rows=model(self.fixture,network)
            backend=(self.incumbent.backend if self.incumbent and self.incumbent.graph==graph
                     else Backend(System(graph),"cholmod_update"))
            # Start from the last accepted factor only. Rejected proposals remain isolated.
            self.solves+=1
            state=backend.propose(g)
            d,m,u=metrics(self.fixture,network,state,rows)
            result=Reading(widths,physical,network,graph,backend,state,rows,d,m,u)
            row.update(area_dbu2=physical.area,minimum_margin_v=round(float(m.min()),9),
                       utilization=round(float(u.max()),8),
                       path=state.diagnostics["path"], feasible=result.feasible)
        except (ValueError,ArithmeticError) as error:
            row["rejection"]=str(error)
            result=None
        self.cache[widths]=result
        return result

    def accept(self,reading):
        if reading:
            reading.backend.commit(reading.state)
            self.incumbent=reading
            self.entries[reading.widths]["accepted"]=True


def uniform(evaluate):
    f=evaluate.fixture
    for level in range(max(map(len,evaluate.catalog))):
        widths=tuple(catalog[min(level,len(catalog)-1)] if i<len(f.mandatory) else 0
                     for i,catalog in enumerate(evaluate.catalog))
        result=evaluate.observe(widths,f"uniform level {level+1}")
        if result and (evaluate.incumbent is None or result.merit<evaluate.incumbent.merit):
            evaluate.accept(result)


def candidates(evaluate, reading, mode):
    f=evaluate.fixture
    ip,scenario=np.unravel_index(np.argmin(reading.margin),reading.margin.shape)
    limiting=f.loads[ip].domain
    weights=None
    if mode=="adjoint":
        weights=adjoint(reading.backend.system,reading.state,reading.rows,ip,scenario)
        evaluate.adjoints+=1
    for i,(current,catalog,strip) in enumerate(zip(reading.widths,evaluate.catalog,f.strips,strict=True)):
        if not current:
            continue
        next_width=next((x for x in catalog if x>current),None)
        if next_width is None:
            continue
        edges=[j for j,e in enumerate(reading.network.edges)
               if e.layer==strip.layer and e.track==strip.track and e.a.net==strip.net]
        if not edges:
            continue
        peak=float(reading.utilization[edges].max())
        if weights is None:
            rank=peak/(next_width-current)
        else:
            delta_g=reading.state.g[edges]*(next_width-current)/current
            gain=float(weights[edges]@delta_g)
            # Favor feasible current repair when the dominant constraint is a capacity violation.
            rank=(gain + .05*max(0,peak-1))/(max(1,strip.stop-strip.start)*(next_width-current))
        design=(*reading.widths[:i],next_width,*reading.widths[i+1:])
        yield (0,-round(rank,14),strip.name),design,f"widen {strip.name} to {next_width} DBU"
    offset=len(f.mandatory)
    for option in f.alternatives:
        count=len(option)
        if not any(reading.widths[offset:offset+count]):
            widths=tuple(evaluate.catalog[i][0] for i in range(offset,offset+count))
            design=(*reading.widths[:offset],*widths,*reading.widths[offset+count:])
            # At a saturated bottleneck, route an alternate ring on the affected rail.
            rank=option[0].net.split(".")[0]!=limiting
            yield (1,rank,option[0].name),design,f"insert {option[0].name}"
        offset+=count


def reinforce(evaluate, mode):
    evaluate.accept(evaluate.observe(evaluate.base,"minimum legal seed"))
    while evaluate.incumbent and not evaluate.incumbent.feasible and not evaluate.exhausted():
        before=evaluate.incumbent
        ranked=sorted(candidates(evaluate,before,mode))
        # Probe both local widening and an alternate route when available.
        widths=[r for r in ranked if r[0][0]==0]
        rings=[r for r in ranked if r[0][0]==1]
        shortlist=(*widths[:3],*rings[:1],*widths[3:],*rings[1:])
        for _,design,edit in shortlist:
            if design in evaluate.cache:
                evaluate.hits+=1
                continue
            trial=evaluate.observe(design,edit)
            if trial and trial.merit < before.merit:
                evaluate.accept(trial)
                break
            if evaluate.exhausted():
                break
        if before is evaluate.incumbent:
            break


def minimum_area_bound(evaluate):
    # All mandatory strips are disjoint on each layer. No candidate can
    # disable or shorten any of these strips.
    mandatory=[strip.metal(width) for strip,width in zip(evaluate.fixture.mandatory,evaluate.base)]
    if any(max(a.box.gaps(b.box))<0 for i,a in enumerate(mandatory) for b in mandatory[i+1:] if a.layer==b.layer):
        raise ValueError("Overlapping mandatory strips invalidate the area certificate")
    return sum(m.box.area for m in mandatory)


def mandatory_pin_cut(fixture):
    """Prove a bound only if the entire route family offers one cut to a single-pin spur."""
    pins={pin.name:pin for pin in fixture.pins}
    for i,load in enumerate(fixture.loads):
        for name in (load.positive,load.negative):
            pin=pins[name]
            spur=next(s for s in fixture.mandatory if s.name==name)
            if pin.layer!="M2" or any(p.name!=name and p.layer=="M2" and p.net==pin.net and
                                      2*spur.track==p.box.x0+p.box.x1 and
                                      2*spur.start < p.box.y0+p.box.y1 < 2*spur.stop for p in pins.values()):
                continue
            if any(s!=spur and s.layer=="M2" and s.net==pin.net and s.track==spur.track
                   for s in fixture.strips):
                continue
            crossings=[s for s in fixture.strips if s.layer=="M1" and s.net==pin.net
                       and s.start<spur.track<s.stop and spur.start<s.track<spur.stop]
            if len(crossings)!=1:
                continue
            label,values=max(fixture.scenarios_ua,key=lambda row:row[1][i])
            demand=Fraction(values[i],1000000)
            if demand>VIA_AMP*DERATING:
                return dict(pin=name,scenario=label,demand_ma=1000*demand,upper_ma=1000*VIA_AMP*DERATING)
    return None


def run_method(fixture,method):
    evaluate=Evaluator(fixture)
    lower=minimum_area_bound(evaluate)
    evaluate.pin_cut=mandatory_pin_cut(fixture)
    if (fixture.area_cap is not None and lower>fixture.area_cap) or evaluate.pin_cut:
        status="proven-infeasible"
    else:
        if method=="uniform":
            uniform(evaluate)
        else:
            reinforce(evaluate,method)
        status="feasible" if evaluate.incumbent and evaluate.incumbent.feasible else "search-exhausted"
    return evaluate, status, lower
