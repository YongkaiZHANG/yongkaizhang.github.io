"""KLayout readback, sparse DC evaluation, and independent ngspice verification."""

from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import klayout.db as kdb
import numpy as np

from research003.solver import Backend, Graph, System
from research004.catalog import Box

from .integration import Cut, Wire, expand, wrap


def kbox(b):
    return kdb.Box(b.x0,b.y0,b.x1,b.y1)


def box(b):
    return Box(b.left,b.bottom,b.right,b.top)


def coords(b):
    return [b.x0,b.y0,b.x1,b.y1]


def merged(wires):
    sets=defaultdict(kdb.Region)
    for w in wires:
        sets[w.layer,w.net].insert(kbox(w.bounds))
    result=[]
    for (layer,net),group in sorted(sets.items()):
        for shape in group.merged().each():
            if not shape.is_box():
                raise ValueError("Current scope permits merged straight rectangular strips")
            result.append(Wire(net,layer,box(shape.bbox())))
    return sorted(result,key=lambda w:(w.layer,w.net,*coords(w.bounds)))


def close(a,b,dist):
    return kbox(a).enlarged(dist-1).touches(kbox(b))


def rules(model,wires,cuts):
    area=defaultdict(int)
    for w in wires:
        layer=model.layers[w.layer]
        width=w.bounds.width if layer.direction=="H" else w.bounds.length
        track=(w.bounds.y0+w.bounds.y1)//2 if layer.direction=="H" else (w.bounds.x0+w.bounds.x1)//2
        if width not in layer.widths or (track-layer.phase)%layer.pitch or not model.die.contains(w.bounds):
            raise ValueError("Metal violates declared width, track, or die bounds")
        if any(c%model.grid for c in coords(w.bounds)):
            raise ValueError("Metal is off manufacturing grid")
        nearby=[b.bounds for b in model.blocked if b.layer==w.layer]
        nearby.extend(p.bounds for p in model.ports.values() if p.layer==w.layer and p.net!=w.net)
        if any(close(w.bounds,b,layer.spacing) for b in nearby):
            raise ValueError("Metal violates blockage or foreign pin clearance")
        area[layer.name]+=w.bounds.area
    for a,b in combinations(wires,2):
        if a.layer==b.layer and close(a.bounds,b.bounds,model.layers[a.layer].spacing):
            raise ValueError("Metal pair violates spacing or isolation")
    real_cuts=[]
    for cut in cuts:
        via=model.vias[cut.via]
        if cut.array not in via.arrays:
            raise ValueError("Via array was not declared")
        pieces=via.boxes(cut.x,cut.y,cut.array)
        if any(not model.die.contains(b) or any(t%model.grid for t in coords(b)) for b in pieces):
            raise ValueError("Via cut outside die or off grid")
        extent=wrap(pieces)
        for layer,margin in zip(via.layers,via.enclosure,strict=True):
            if not any(w.net==cut.net and w.layer==layer and w.bounds.contains(expand(extent,margin)) for w in wires):
                raise ValueError("Via lacks same-net enclosure on both layers")
        for piece in pieces:
            if any(name==via.name and close(piece,other,via.spacing) for name,other in real_cuts):
                raise ValueError("Via cut spacing violation")
            real_cuts.append((via.name,piece))
    if (sum(area.values())>model.area or len(real_cuts)>model.max_cuts
            or any(area[name]>limit for name,limit in model.per_layer_area.items())):
        raise ValueError("Metal area or cut budget exceeded")
    return {"metal_area_dbu2":sum(area.values()),"area_by_layer_dbu2":dict(area),"via_cuts":len(real_cuts)}


def extract(model,wires,cuts):
    contacts=defaultdict(set)
    ports={}
    branches=[]

    def attach(layer,x,y,net):
        candidates=[w for w in wires if w.layer==layer and w.bounds.x0<x<w.bounds.x1 and w.bounds.y0<y<w.bounds.y1]
        if len(candidates)!=1 or candidates[0].net!=net:
            raise ValueError(f"Open or ambiguous contact at {net} {layer} ({x},{y})")
        wire=candidates[0]
        if model.layers[layer].direction=="H":
            if 2*y!=wire.bounds.y0+wire.bounds.y1: raise ValueError("Off-center horizontal contact")
        elif 2*x!=wire.bounds.x0+wire.bounds.x1:
            raise ValueError("Off-center vertical contact")
        node=(layer,x,y,net)
        contacts[wire].add(node)
        return node

    for p in model.ports.values():
        hits=[w for w in wires if w.layer==p.layer and kbox(w.bounds).touches(kbox(p.bounds))]
        if len(hits)!=1 or hits[0].net!=p.net or max(hits[0].bounds.gaps(p.bounds))>=0:
            raise ValueError(f"{p.name}: missing or ambiguous conductive pin contact on {p.layer}")
        ports[p.name]=attach(*p.node,p.net)
    for c in cuts:
        via=model.vias[c.via]
        a,b=[attach(layer,c.x,c.y,c.net) for layer in via.layers]
        for piece in via.boxes(c.x,c.y,c.array):
            branches.append((a,b,via.resistance,via.capacity*(1-model.guard),via.name,coords(piece)))
    for wire in wires:
        if not contacts[wire]:
            raise ValueError("Unattached metal")
        layer=model.layers[wire.layer]
        width=wire.bounds.width if layer.direction=="H" else wire.bounds.length
        points=sorted(contacts[wire])
        for a,b in zip(points,points[1:]):
            length=abs(a[1]-b[1])+abs(a[2]-b[2])
            branches.append((a,b,layer.sheet*length/width,layer.amp_per_um*width*model.units*(1-model.guard),layer.name,None))
    nodes=sorted(set(ports.values())|{node for branch in branches for node in branch[:2]})
    index={node:i for i,node in enumerate(nodes)}
    return nodes,{name:index[node] for name,node in ports.items()},[
        (index[a],index[b],r,amp,layer,cut) for a,b,r,amp,layer,cut in branches]


def circuit(model,nodes,ports,branches):
    modes=tuple(model.scenarios)
    injections=np.zeros((len(nodes),len(modes)))
    for name,(p,n,_) in model.transfers.items():
        loads=[model.scenarios[k][name] for k in modes]
        injections[ports[p]]-=loads
        injections[ports[n]]+=loads
    sources=tuple((ports[p.name],(p.voltage,)*len(modes)) for p in model.ports.values() if p.voltage is not None)
    return Graph(tuple(b[:2] for b in branches),tuple(map(tuple,injections)),sources)


def report(model,ports,branches,voltages,currents):
    modes=tuple(model.scenarios)
    if (voltages.ndim!=2 or currents.shape!=(len(branches),len(modes))
            or voltages.shape[1]!=len(modes) or not np.isfinite(voltages).all() or not np.isfinite(currents).all()):
        raise ValueError("Incomplete or invalid electrical observations")
    properties={}
    for i,scenario in enumerate(modes):
        delivered={name:float(voltages[ports[p],i]-voltages[ports[n],i]) for name,(p,n,_) in model.transfers.items()}
        margin={name:v-model.transfers[name][2] for name,v in delivered.items()}
        utilization=[float(abs(amps)/b[3]) for amps,b in zip(currents[:,i],branches,strict=True)]
        properties[scenario]={"voltages_v":voltages[:,i].tolist(),"signed_currents_a":currents[:,i].tolist(),
                              "utilization":utilization,"delivered_v":delivered,"margin_v":margin}
    min_margin=min(v for row in properties.values() for v in row["margin_v"].values())
    max_use=max(v for row in properties.values() for v in row["utilization"])
    return {"feasible":min_margin>=0 and max_use<=1,"minimum_margin_v":min_margin,
            "maximum_utilization":max_use,"scenarios":properties}


def evaluate(model,wires,cuts,method="cholmod_fresh",*,on_solve=None):
    wires=merged(wires)
    resources=rules(model,wires,cuts)
    nodes,ports,branches=extract(model,wires,cuts)
    graph=circuit(model,nodes,ports,branches)
    if on_solve is not None:
        on_solve()
    state=Backend(System(graph),method).propose([1/b[2] for b in branches])
    result=report(model,ports,branches,state.voltage,state.current)
    return dict(result,resources=resources,nodes=[dict(layer=l,x=x,y=y,net=net) for l,x,y,net in nodes],ports=ports,
                branches=[dict(a=a,b=b,resistance_ohms=r,capacity_a=c,layer=l,cut_box=cb) for a,b,r,c,l,cb in branches])


def physical_map(model):
    return {entry.name:list(entry.gds) for entry in (*model.layers.values(),*model.vias.values())}


def fixture_geometry(model):
    return {
        "die":coords(model.die),
        "ips":{name:dict(domain=ip["domain"],box=coords(ip["box"])) for name,ip in model.ips.items()},
        "pins":{p.name:dict(layer=p.layer,net=p.net,box=coords(p.bounds)) for p in model.ports.values()},
        "blockages":[dict(layer=w.layer,box=coords(w.bounds)) for w in model.blocked],
    }


def write_gds(model,wires,cuts,path):
    layout=kdb.Layout()
    layout.dbu=model.units
    cell=layout.create_cell("CHIP_PDN")
    pairs=physical_map(model)
    metal=[dict(layer=w.layer,net=w.net,box=coords(w.bounds)) for w in merged(wires)]
    arrays=[dict(layer=c.via,net=c.net,center=[c.x,c.y],array=list(c.array)) for c in cuts]
    for row in metal:
        cell.shapes(layout.layer(*pairs[row["layer"]])).insert(kdb.Box(*row["box"]))
    for cut in cuts:
        via=model.vias[cut.via]
        shapes=cell.shapes(layout.layer(*via.gds))
        for b in via.boxes(cut.x,cut.y,cut.array):
            shapes.insert(kbox(b))
    config=kdb.SaveLayoutOptions()
    config.gds2_write_timestamps=False
    layout.write(str(path),config)
    return dict(schema=2,physical_layers=pairs,fixture=fixture_geometry(model),metal=metal,vias=arrays)


def gds_readback(model,path,manifest):
    pairs=physical_map(model)
    if manifest["schema"]!=2 or manifest["physical_layers"]!=pairs or manifest["fixture"]!=fixture_geometry(model):
        raise ValueError("GDS sidecar mapping, pins, IPs, blockages, or die disagree with original input")
    actual=kdb.Layout()
    actual.read(str(path))
    cell=actual.top_cell()
    if cell is None or any(cell.each_inst()) or abs(actual.dbu-model.units)>1e-12:
        raise ValueError("Unexpected GDS hierarchy or DBU")

    physical={tuple(pair):name for name,pair in pairs.items()}
    read=defaultdict(Counter)
    for idx in actual.layer_indexes():
        shapes=cell.shapes(idx)
        if shapes.is_empty():
            continue
        info=actual.get_info(idx)
        name=physical.get((info.layer,info.datatype))
        if name is None or any(not s.is_box() for s in shapes.each()):
            raise ValueError("Unmapped or nonrectangular GDS geometry")
        read[name].update(box(s.box) for s in shapes.each())

    expected=defaultdict(Counter)
    wires=[]
    cuts=[]
    for row in manifest["metal"]:
        layer,net=row["layer"],row["net"]
        if layer not in model.layers or net not in model.nets:
            raise ValueError("Unknown metal layer or net in GDS sidecar")
        bounds=Box(*row["box"])
        expected[layer][bounds]+=1
        wires.append(Wire(net,layer,bounds))
    for row in manifest["vias"]:
        via=model.vias[row["layer"]]
        array=tuple(row["array"])
        x,y=row["center"]
        if array not in via.arrays or row["net"] not in model.nets:
            raise ValueError("Invalid via array or net in GDS sidecar")
        expected[via.name].update(via.boxes(x,y,array))
        cuts.append(Cut(row["net"],via.name,x,y,array))
    if read!=expected:
        raise ValueError("GDS physical shapes differ from sidecar geometry")
    # Build unlabeled conductor regions from actual readback and original
    # placed pin polygons. Existing IP metal is not written into the PDN GDS.
    regions={name:kdb.Region([kbox(bounds) for bounds in read[name]]) for name in pairs}
    for p in model.ports.values():
        regions[p.layer].insert(kbox(p.bounds))
    return tuple(wires),tuple(cuts),regions


def check_connectivity(model,regions,nodes):
    extractor=kdb.LayoutToNetlist("PDN",model.units)
    for name,region in regions.items():
        extractor.register(region,name)
        extractor.connect(region)
    for via in model.vias.values():
        for layer in via.layers:
            extractor.connect(regions[layer],regions[via.name])
    extractor.extract_netlist()
    clusters={}
    nets={}
    for node in nodes:
        rail=extractor.probe_net(regions[node["layer"]],kdb.Point(node["x"],node["y"]))
        net=node["net"]
        if (rail is None or clusters.setdefault(rail.cluster_id,net)!=net
                or nets.setdefault(net,rail.cluster_id)!=rail.cluster_id):
            raise ValueError("Independent KLayout connectivity found a missing, shorted, or open rail")


def spice(model,reference):
    nodes=reference["nodes"]
    ports=reference["ports"]
    branches=reference["branches"]
    with TemporaryDirectory() as temp:
        path=Path(temp)
        for name,scenario in model.scenarios.items():
            lines=["Chip integration independent DC check"]
            for i,b in enumerate(branches):
                lines.append(f"R{i} n{b['a']} n{b['b']} {b['resistance_ohms']:.17g}")
            for i,p in enumerate(model.ports.values()):
                if p.voltage is not None:
                    lines.append(f"V{i} n{ports[p.name]} 0 {p.voltage:.17g}")
            for i,(label,(a,b,_)) in enumerate(model.transfers.items()):
                lines.append(f"I{i} n{ports[a]} n{ports[b]} {scenario[label]:.17g}")
            lines+= [".control","set numdgt=16","set wr_singlescale","op",
                     "wrdata result.dat "+" ".join(f"v(n{i})" for i in range(len(nodes))),
                     "quit",".endc",".end"]
            (path/"model.cir").write_text("\n".join(lines)+"\n")
            result=path/"result.dat"
            result.unlink(missing_ok=True)
            try:
                subprocess.run(["ngspice","-b","model.cir"],cwd=path,check=True,capture_output=True,timeout=30)
                voltage=np.array([float(v) for v in result.read_text().split()][1:])
            except (OSError,ValueError,subprocess.SubprocessError) as error:
                raise ValueError(f"Independent ngspice verification unavailable in {name}: {error}") from error
            expected=reference["scenarios"][name]
            if (voltage.shape!=(len(nodes),) or not np.isfinite(voltage).all()
                    or np.max(np.abs(voltage-expected["voltages_v"]))>1e-9):
                raise ValueError(f"ngspice voltage disagreement in {name}")
            amps=np.array([(voltage[b["a"]]-voltage[b["b"]])/b["resistance_ohms"] for b in branches])
            if np.max(np.abs(amps-expected["signed_currents_a"]))>1e-9:
                raise ValueError(f"ngspice current disagreement in {name}")
            if (any(voltage[ports[a]]-voltage[ports[b]]<limit for a,b,limit in model.transfers.values())
                    or any(abs(i)>b["capacity_a"] for i,b in zip(amps,branches,strict=True))):
                raise ValueError(f"ngspice rejects voltage or current capacity in {name}")


def gds_check(model,wires,cuts,incumbent):
    with TemporaryDirectory() as temp:
        path=Path(temp)/"layout.gds"
        manifest=write_gds(model,wires,cuts,path)
        actual,connections,regions=gds_readback(model,path,manifest)
        if tuple(merged(wires))!=tuple(merged(actual)) or connections!=cuts:
            raise ValueError("GDS does not match candidate geometry")
        reference=evaluate(model,actual,connections,"superlu")
        check_connectivity(model,regions,reference["nodes"])
        if (not reference["feasible"] or reference["nodes"]!=incumbent["nodes"]
                or reference["branches"]!=incumbent["branches"]):
            raise ValueError("Independent extracted circuit or feasibility disagrees")
        for name,row in reference["scenarios"].items():
            for field in ("voltages_v","signed_currents_a"):
                if not np.allclose(row[field],incumbent["scenarios"][name][field],rtol=0,atol=1e-9):
                    raise ValueError("Independent sparse solve disagrees")
        spice(model,reference)
        checksum=sha256(path.read_bytes()).hexdigest()
    return {"die":coords(model.die),"dbu_um":model.units,"provenance":model.provenance,
            "gds_sha256":checksum,"physical_layers":physical_map(model),"verification":["KLayout GDS and connectivity","SuperLU","ngspice all workloads"],
            "wires":[dict(net=w.net,layer=w.layer,box=coords(w.bounds)) for w in merged(actual)],
            "vias":[{**asdict(c),"cut_boxes":[coords(b) for b in model.vias[c.via].boxes(c.x,c.y,c.array)]}
                    for c in connections]}
