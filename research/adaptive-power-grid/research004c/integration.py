"""Input-driven upper-metal PDN synthesis for placed IPs."""

from dataclasses import dataclass, replace
from itertools import product
from math import isfinite
from time import perf_counter

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from research004.catalog import Box


class NoRoute(ValueError):
    """The bounded route search did not construct a candidate."""


def number(value, name, minimum=0, *, positive=False):
    if (type(value) not in (int,float) or not isfinite(value) or value<minimum
            or (positive and value==minimum)):
        raise ValueError(f"{name} must be finite and in range")
    return value


def integer(value, name, minimum=0):
    if type(value) is not int or value<minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def rectangle(values, grid):
    if len(values)!=4 or any(type(x) is not int or x%grid for x in values):
        raise ValueError("Rectangles require four integer coordinates on the manufacturing grid")
    return Box(*values)


def contains(box, x, y):
    return box.x0<=x<=box.x1 and box.y0<=y<=box.y1


def gds_pair(value):
    # Version 1 previously accepted a layer number alone.
    if type(value) is int:
        value=(value,0)
    layer,datatype=(integer(part,"GDS layer/datatype") for part in value)
    if max(layer,datatype)>65535:
        raise ValueError("GDS layer and datatype must fit unsigned 16-bit integers")
    return layer,datatype


@dataclass(frozen=True)
class Layer:
    name: str
    direction: str
    gds: tuple[int,int]
    pitch: int
    phase: int
    widths: tuple[int,...]
    spacing: int
    sheet: float
    amp_per_um: float


@dataclass(frozen=True)
class Via:
    name: str
    layers: tuple[str,str]
    gds: tuple[int,int]
    size: int
    spacing: int
    enclosure: tuple[int,int]
    resistance: float
    capacity: float
    arrays: tuple[tuple[int,int],...]

    def boxes(self,x,y,array):
        nx,ny=array
        pitch=self.size+self.spacing
        left=x-((nx-1)*pitch+self.size)//2
        bottom=y-((ny-1)*pitch+self.size)//2
        return tuple(Box(left+i*pitch,bottom+j*pitch,left+i*pitch+self.size,bottom+j*pitch+self.size)
                     for i in range(nx) for j in range(ny))


@dataclass(frozen=True)
class Port:
    name: str
    net: str
    layer: str
    bounds: Box
    voltage: float|None

    @property
    def node(self):
        return self.layer,(self.bounds.x0+self.bounds.x1)//2,(self.bounds.y0+self.bounds.y1)//2


@dataclass(frozen=True)
class Wire:
    net: str
    layer: str
    bounds: Box


@dataclass(frozen=True)
class Cut:
    net: str
    via: str
    x: int
    y: int
    array: tuple[int,int]


@dataclass(frozen=True)
class Model:
    die: Box
    ips: dict
    nets: tuple
    layers: dict
    vias: dict
    ports: dict
    transfers: dict
    scenarios: dict
    blocked: tuple
    units: float
    grid: int
    guard: float
    area: int
    per_layer_area: dict
    max_cuts: int
    attempts: int
    node_limit: int
    optimization_steps: int
    provenance: str


def allowed_keys(record, keys, label):
    unknown=set(record)-set(keys.split())
    if unknown:
        raise ValueError(f"{label}: unsupported fields {', '.join(sorted(unknown))}")


def parse(problem, constraints):
    allowed_keys(problem,"version die domains ips ports transfers scenarios blockages","problem")
    allowed_keys(constraints,"version provenance dbu_um manufacturing_grid layers vias capacity_derating max_metal_area "
                 "max_via_cuts attempts max_nodes per_layer_area optimization_steps","constraints")
    if problem["version"]!=1 or constraints["version"]!=1:
        raise ValueError("Use version 1 input")
    provenance=constraints["provenance"]
    if not isinstance(provenance,str) or not provenance.strip():
        raise ValueError("Technology/assumption provenance is required")
    grid=integer(constraints["manufacturing_grid"],"manufacturing_grid",1)
    units=number(constraints["dbu_um"],"dbu_um",positive=True)
    die=rectangle(problem["die"],grid)
    layers={}
    for name,row in constraints["layers"].items():
        allowed_keys(row,"direction gds pitch phase widths spacing sheet_ohms amp_per_um",name)
        pitch=integer(row["pitch"],"pitch",grid)
        phase=integer(row["phase"],"phase")
        spacing=integer(row["spacing"],"spacing",grid)
        widths=tuple(sorted({integer(w,"width",2*grid) for w in row["widths"]}))
        direction=row["direction"]
        if (not widths or direction not in ("H","V") or phase>=pitch or pitch%grid or phase%grid
                or spacing%grid or any(w%(2*grid) for w in widths) or widths[-1]+spacing>pitch):
            raise ValueError(f"{name}: unsupported direction, grid, or width exceeds track resource")
        layers[name]=Layer(name,direction,gds_pair(row["gds"]),pitch,phase,widths,spacing,
                           number(row["sheet_ohms"],"sheet_ohms",positive=True),
                           number(row["amp_per_um"],"amp_per_um",positive=True))
    vias={}
    stack=tuple(layers)
    for name,row in constraints["vias"].items():
        allowed_keys(row,"layers gds size spacing enclosure cut_ohms cut_capacity_a arrays",name)
        lower,upper=row["layers"]
        if lower not in layers or upper not in layers or stack.index(upper)!=stack.index(lower)+1:
            raise ValueError(f"{name}: via must connect adjacent layers in declared stack order")
        if layers[lower].direction==layers[upper].direction:
            raise ValueError("This route family requires orthogonal adjacent layers at vias")
        size=integer(row["size"],"via size",2*grid)
        spacing=integer(row["spacing"],"via spacing",grid)
        enclosure=tuple(integer(x,"enclosure") for x in row["enclosure"])
        arrays=tuple(sorted({(integer(x,"array columns",1),integer(y,"array rows",1))
                              for x,y in row["arrays"]}, key=lambda a:(a[0]*a[1],a)))
        if (len(enclosure)!=2 or size%(2*grid) or spacing%(2*grid)
                or any(x%grid for x in enclosure) or not arrays or any(x*y>64 for x,y in arrays)):
            raise ValueError(f"{name}: unsupported via grid or array")
        vias[name]=Via(name,(lower,upper),gds_pair(row["gds"]),size,spacing,enclosure,
                       number(row["cut_ohms"],"via resistance",positive=True),
                       number(row["cut_capacity_a"],"via capacity",positive=True),arrays)
    ids=[i.gds for i in (*layers.values(),*vias.values())]
    if not layers or set(layers)&set(vias) or len(set(ids))!=len(ids):
        raise ValueError("Each metal or via requires a unique name and GDS layer/datatype pair")
    domains=problem["domains"]
    for name,domain in domains.items():
        allowed_keys(domain,"supply return",name)
    if not domains or any(d["supply"]==d["return"] for d in domains.values()):
        raise ValueError("Declare separate explicit supply/return nets per domain")
    nets=tuple(dict.fromkeys(net for d in domains.values() for net in (d["supply"],d["return"])))
    if not all(isinstance(net,str) and net for net in nets):
        raise ValueError("Each rail needs a nonempty name")

    ips={}
    for name,row in problem["ips"].items():
        allowed_keys(row,"box domain",name)
        bounds=rectangle(row["box"],grid)
        if not die.contains(bounds) or row["domain"] not in domains:
            raise ValueError("IP extends beyond die or has an invalid domain")
        if any(max(bounds.gaps(existing["box"]))<0 for existing in ips.values()):
            raise ValueError("Placed IP footprints overlap")
        ips[name]={"box":bounds,"domain":row["domain"]}
    ports={}
    for name,row in problem["ports"].items():
        allowed_keys(row,"box layer net source_v ip",name)
        bounds=rectangle(row["box"],grid)
        layer = layers[row["layer"]]
        net=row["net"]
        if net not in nets or not die.contains(bounds):
            raise ValueError("Port outside die or on an undeclared rail")
        source=row.get("source_v")
        if source is not None:
            number(source,"source_v")
            if "ip" in row:
                raise ValueError("Source and load port roles must be explicit")
        else:
            ip=ips[row["ip"]]
            domain=domains[ip["domain"]]
            if not ip["box"].contains(bounds) or net not in (domain["supply"],domain["return"]):
                raise ValueError("Pin is outside its placed IP or not mapped to its domain")
        port=Port(name,net,layer.name,bounds,source)
        if any((a+b)%(2*grid) for a,b in ((bounds.x0,bounds.x1),(bounds.y0,bounds.y1))):
            raise ValueError(f"{name}: pin center is off grid")
        coordinate=port.node[2 if layer.direction=="H" else 1]
        if (coordinate-layer.phase)%layer.pitch:
            raise ValueError(f"{name}: centered access is off the declared routing tracks")
        for other in ports.values():
            if other.layer!=port.layer:
                continue
            gap=max(bounds.gaps(other.bounds))
            if port.net!=other.net and gap<layer.spacing:
                raise ValueError(f"{name}: foreign-net pin spacing or overlap with {other.name}")
            if gap<=0:
                raise ValueError(f"{name}: touching same-layer pins are unsupported ({other.name})")
        ports[name]=port
    transfers={}
    for name,row in problem["transfers"].items():
        allowed_keys(row,"supply return minimum_v",name)
        a,b=(ports[row[k]] for k in ("supply","return"))
        if a.voltage is not None or b.voltage is not None or a.net==b.net:
            raise ValueError("Each transfer uses load pins on distinct supply and return rails")
        ip_name=problem["ports"][a.name]["ip"]
        expected_domain=domains[ips[ip_name]["domain"]]
        if (problem["ports"][b.name]["ip"]!=ip_name or
                (a.net,b.net)!=(expected_domain["supply"],expected_domain["return"])):
            raise ValueError("Transfer must use correctly oriented supply and return pins on the same IP")
        transfers[name]=(a.name,b.name,number(row["minimum_v"],"minimum_v",positive=True))
    sinks={p.name for p in ports.values() if p.voltage is None}
    if not transfers or sinks!={term for a,b,_ in transfers.values() for term in (a,b)}:
        raise ValueError("Every load pin must participate in an explicit transfer")
    if set(nets)!={p.net for p in ports.values() if p.voltage is not None}:
        raise ValueError("Every declared rail needs a source")
    scenarios=problem["scenarios"]
    if not scenarios or any(set(row)!=set(transfers) for row in scenarios.values()):
        raise ValueError("Every workload must define every transfer exactly once")
    for row in scenarios.values():
        for amps in row.values():
            number(amps,"load current")
    blocked=[]
    for row in problem["blockages"]:
        allowed_keys(row,"layer box","blockage")
        bounds=rectangle(row["box"],grid)
        if row["layer"] not in layers or not die.contains(bounds):
            raise ValueError("Invalid blockage layer or bounds")
        blocked.append(Wire("",row["layer"],bounds))
    guard=number(constraints["capacity_derating"],"capacity_derating")
    if guard>=1:
        raise ValueError("Capacity derating must be below 1")
    layer_budgets = {name:integer(limit,"layer metal budget",1)
                     for name,limit in constraints.get("per_layer_area",{}).items()}
    if not set(layer_budgets)<=set(layers):
        raise ValueError("Metal resource limit uses an undeclared layer")
    return Model(die,ips,nets,layers,vias,ports,transfers,scenarios,tuple(blocked),units,grid,guard,
                 integer(constraints["max_metal_area"],"metal budget",1),layer_budgets,
                 integer(constraints["max_via_cuts"],"via budget"),
                 integer(constraints["attempts"],"attempts",1),
                 integer(constraints.get("max_nodes",15000),"max_nodes",1),
                 integer(constraints.get("optimization_steps",48),"optimization_steps"),provenance)


def expand(box, pad):
    return Box(box.x0-pad,box.y0-pad,box.x1+pad,box.y1+pad)


def wrap(boxes):
    return Box(min(b.x0 for b in boxes),min(b.y0 for b in boxes),
               max(b.x1 for b in boxes),max(b.y1 for b in boxes))


def box_wire(a,b,width):
    _,x,y=a
    _,u,v=b
    half=width//2
    return Box(min(x,u)-half,min(y,v)-half,max(x,u)+half,max(y,v)+half)


def coordinates(model):
    die=model.die
    xs={p.node[1] for p in model.ports.values()}
    ys={p.node[2] for p in model.ports.values()}
    tracks={}
    for layer in model.layers.values():
        low,high=(die.y0,die.y1) if layer.direction=="H" else (die.x0,die.x1)
        first=low+(layer.phase-low)%layer.pitch
        if (high-first)//layer.pitch>model.node_limit:
            raise NoRoute("Track count exceeds configured graph limit")
        tracks[layer.name]=tuple(range(first,high+1,layer.pitch))
        (ys if layer.direction=="H" else xs).update(tracks[layer.name])
    count=sum(len(tracks[layer.name])*(len(xs) if layer.direction=="H" else len(ys))
              for layer in model.layers.values())
    if count>model.node_limit:
        raise NoRoute(f"Track graph requires {count} nodes, above configured limit")
    return tracks,sorted(xs),sorted(ys)


def route(model, lattice, width_index, array_index, net_order, *,
          fixed=((),()), resource_cost=False):
    tracks,xs,ys=lattice
    widths={l.name:l.widths[min(width_index,len(l.widths)-1)] for l in model.layers.values()}
    wires,cuts=map(list,fixed)
    for net in net_order:
        forbidden={name:[w.bounds for w in (*model.blocked,*wires) if w.layer==name]
                   + [p.bounds for p in model.ports.values() if p.net!=net and p.layer==name]
                   for name in model.layers}
        def allowed(layer,bounds):
            return model.die.contains(bounds) and not any(
                max(bounds.gaps(other))<model.layers[layer].spacing for other in forbidden[layer])

        nodes=[]
        indexed={}
        links={}
        def add(a,b,weight,shape):
            if a not in indexed: indexed[a]=len(nodes); nodes.append(a)
            if b not in indexed: indexed[b]=len(nodes); nodes.append(b)
            links[tuple(sorted((indexed[a],indexed[b])))]=(weight,shape)

        for layer in model.layers.values():
            h=layer.direction=="H"
            axis=xs if h else ys
            for line in tracks[layer.name]:
                for start,end in zip(axis,axis[1:]):
                    a,b=((layer.name,start,line),(layer.name,end,line)) if h else ((layer.name,line,start),(layer.name,line,end))
                    bound=box_wire(a,b,widths[layer.name])
                    if allowed(layer.name,bound):
                        width=widths[layer.name]
                        cost=(end-start)*(width if resource_cost else layer.sheet/width)
                        add(a,b,cost,Wire(net,layer.name,bound))
        for via in model.vias.values():
            lower,upper=via.layers
            lower_tracks,upper_tracks=tracks[lower],tracks[upper]
            h=model.layers[lower].direction=="H"
            for t,u in product(lower_tracks,upper_tracks):
                x,y=(u,t) if h else (t,u)
                a,b=(lower,x,y),(upper,x,y)
                if a not in indexed or b not in indexed:
                    continue
                choices=via.arrays[min(array_index,len(via.arrays)-1):]+via.arrays[:min(array_index,len(via.arrays)-1)]
                for array in choices:
                    boxes=via.boxes(x,y,array)
                    if any(max(bx.gaps(by))<via.spacing for cut in cuts if cut.via==via.name for bx in boxes
                           for by in via.boxes(cut.x,cut.y,cut.array)):
                        continue
                    landing=wrap(boxes)
                    if all(box_wire(n,n,widths[n[0]]).contains(expand(landing,margin))
                           for n,margin in zip((a,b),via.enclosure,strict=True)):
                        cost=sum(b.area for b in boxes) if resource_cost else via.resistance/len(boxes)+.01
                        add(a,b,cost,Cut(net,via.name,x,y,array))
                        break
        t_ports=[p for p in model.ports.values() if p.net==net]
        root=next(p for p in t_ports if p.voltage is not None)
        if any(p.node not in indexed for p in t_ports):
            raise NoRoute(f"No legal access for {next(p.name for p in t_ports if p.node not in indexed)}")
        graph=coo_matrix(([entry[0] for entry in links.values()],tuple(zip(*links))),shape=(len(nodes),len(nodes))).tocsr()
        active={indexed[root.node]}
        chosen=set()
        targets=sorted(t_ports,key=lambda p:(-abs(p.node[1]-root.node[1])-abs(p.node[2]-root.node[2]),p.name)) if resource_cost else t_ports
        for port in targets:
            start=indexed[port.node]
            if start in active:
                continue
            distances,previous=dijkstra(graph,directed=False,indices=start,return_predecessors=True)
            end=min(active,key=lambda idx:(distances[idx],idx))
            if not np.isfinite(distances[end]):
                raise NoRoute(f"No route to {port.name} on {net}")
            while end!=start:
                before=int(previous[end])
                chosen.add(tuple(sorted((before,end))))
                active.add(before)
                end=before
        for key in sorted(chosen):
            shape=links[key][1]
            (wires if isinstance(shape,Wire) else cuts).append(shape)
    return tuple(wires),tuple(cuts)


def improve(model,lattice,wires,cuts,record,width_index,array_index):
    """Bounded descent from a feasible incumbent. Each accepted move saves a resource."""
    from .verify_integration import evaluate, merged

    wires=tuple(merged(wires))
    inspected=0
    solves=0
    accepted=[]

    def consider(candidate_wires,candidate_cuts,kind):
        nonlocal inspected,solves,wires,cuts,record
        if inspected>=model.optimization_steps:
            return False
        inspected+=1
        candidate_wires=tuple(merged(candidate_wires))
        old=record["resources"]
        area=sum(w.bounds.area for w in candidate_wires)
        count=sum(c.array[0]*c.array[1] for c in candidate_cuts)
        if (area>old["metal_area_dbu2"] or count>old["via_cuts"]
                or (area,count)==(old["metal_area_dbu2"],old["via_cuts"])):
            return False
        try:
            candidate=evaluate(model,candidate_wires,candidate_cuts,on_solve=count_solve)
        except (ValueError,ArithmeticError):
            return False
        if not candidate["feasible"]:
            return False
        wires,cuts,record=candidate_wires,candidate_cuts,candidate
        accepted.append(kind)
        return True

    def count_solve():
        nonlocal solves
        solves+=1

    # Try alternative paths for one rail at a time, keeping the other rails
    # fixed. Dijkstra uses metal area and cut footprint as edge costs here.
    for net in model.nets:
        if inspected>=model.optimization_steps:
            break
        fixed=(tuple(w for w in wires if w.net!=net),tuple(c for c in cuts if c.net!=net))
        try:
            candidate=route(model,lattice,width_index,array_index,(net,),fixed=fixed,resource_cost=True)
        except NoRoute:
            inspected+=1
            continue
        consider(*candidate,"alternate path")

    for i,cut in enumerate(cuts):
        if inspected>=model.optimization_steps:
            break
        for array in model.vias[cut.via].arrays:
            if array[0]*array[1]>=cut.array[0]*cut.array[1] or inspected>=model.optimization_steps:
                break
            candidate=cuts[:i]+(replace(cut,array=array),)+cuts[i+1:]
            if consider(wires,candidate,"smaller via array"):
                break

    # Update whole straight strips. Junctions between touching strips of
    # different width are outside the current extraction model.
    for wire in sorted(wires,key=lambda w:-w.bounds.area):
        if inspected>=model.optimization_steps:
            break
        layer=model.layers[wire.layer]
        old=wire.bounds.width if layer.direction=="H" else wire.bounds.length
        for width in layer.widths:
            if width>=old or inspected>=model.optimization_steps:
                break
            shrunk=replace(wire,bounds=expand(wire.bounds,(width-old)//2))
            candidate=tuple(shrunk if w==wire else w for w in wires)
            if consider(candidate,cuts,"narrower strip"):
                break
    return wires,cuts,record,dict(proposals=inspected,solves=solves,accepted=accepted)


def synthesize(problem, constraints):
    """Return a verified layout or an explicit invalid, exhausted or infeasible status."""
    from .verify_integration import evaluate, gds_check
    start=perf_counter()
    solves=0
    history=[]
    try:
        model=parse(problem,constraints)
        lattice=coordinates(model)
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as error:
        return {"status":"search-exhausted" if isinstance(error,NoRoute) else "invalid-input",
                "diagnostics":[str(error)],"solves":0,"total_s":perf_counter()-start}
    setup=perf_counter()-start
    # Positive-area metal at the source is mandatory. Compare the minimum
    # supported strip cross-section, a conservative lower bound on union area.
    floor=min(l.widths[0]**2 for l in model.layers.values())
    if model.area<floor:
        return {"status":"proven-infeasible","diagnostics":[f"Budget {model.area} DBU² below mandatory landing lower bound {floor} DBU²"],
                "solves":0,"setup_s":setup,"total_s":perf_counter()-start}
    max_width=max(len(l.widths) for l in model.layers.values())
    max_array=max((len(v.arrays) for v in model.vias.values()),default=1)
    orders=tuple(dict.fromkeys((model.nets,tuple(reversed(model.nets)))))
    seen=set()
    verification=0.0

    def verify(wires,cuts,record):
        nonlocal verification
        stamp=perf_counter()
        try:
            return gds_check(model,wires,cuts,record)
        finally:
            verification+=perf_counter()-stamp

    def count_solve():
        nonlocal solves
        solves+=1

    for attempt,(w,a,order) in enumerate(product(range(max_width),range(max_array),orders)):
        if attempt>=model.attempts:
            break
        try:
            wires,cuts=route(model,lattice,w,a,order)
            identity=(frozenset(wires),frozenset(cuts))
            if identity in seen:
                continue
            seen.add(identity)
            record=evaluate(model,wires,cuts,on_solve=count_solve)
            history.append({"width_choice":w,"array_choice":a,"order":order,
                            "margin_v":record["minimum_margin_v"],"utilization":record["maximum_utilization"]})
            if record["feasible"]:
                evidence=verify(wires,cuts,record)
                seed={"resources":record["resources"],"margin_v":record["minimum_margin_v"],
                      "utilization":record["maximum_utilization"],"gds_sha256":evidence["gds_sha256"]}
                improved_wires,improved_cuts,improved,optimization=improve(model,lattice,wires,cuts,record,w,a)
                solves+=optimization["solves"]
                if optimization["accepted"]:
                    try:
                        evidence=verify(improved_wires,improved_cuts,improved)
                    except (ValueError,ArithmeticError) as error:
                        optimization["fallback"]=str(error)
                    else:
                        record=improved
                return {"status":"feasible","layout":evidence,"electrical":record,"diagnostics":history,
                        "seed":seed,"optimization":optimization,"solves":solves,"setup_s":setup,
                        "verification_s":verification,"total_s":perf_counter()-start}
        except (ValueError,ArithmeticError) as error:
            history.append({"width_choice":w,"array_choice":a,"order":order,"rejected":str(error)})
    return {"status":"search-exhausted","diagnostics":history,"solves":solves,
            "setup_s":setup,"verification_s":verification,"total_s":perf_counter()-start}
