"""KLayout readback, sparse DC evaluation, and independent ngspice verification."""

from collections import defaultdict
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


def evaluate(model,wires,cuts,method="cholmod_fresh"):
    wires=merged(wires)
    resources=rules(model,wires,cuts)
    nodes,ports,branches=extract(model,wires,cuts)
    graph=circuit(model,nodes,ports,branches)
    state=Backend(System(graph),method).propose([1/b[2] for b in branches])
    result=report(model,ports,branches,state.voltage,state.current)
    return dict(result,resources=resources,nodes=[dict(layer=l,x=x,y=y,net=net) for l,x,y,net in nodes],ports=ports,
                branches=[dict(a=a,b=b,resistance_ohms=r,capacity_a=c,layer=l,cut_box=cb) for a,b,r,c,l,cb in branches])


def write_gds(model,wires,cuts,path):
    layout=kdb.Layout()
    layout.dbu=model.units
    cell=layout.create_cell("CHIP_PDN")
    manifest={}
    def add(number,role,name,net,rectangles):
        datatype=len(manifest)
        if datatype>65535:
            raise ValueError("GDS datatype limit reached")
        key=(number,datatype)
        manifest[key]=(role,name,net)
        layer=layout.layer(*key)
        for b in rectangles:
            cell.shapes(layer).insert(kbox(b))
    add(60000,"die","","",[model.die])
    for name,ip in model.ips.items():
        add(60001,"ip",name,ip["domain"],[ip["box"]])
    for p in model.ports.values():
        add(60002,"port",p.name,p.net,[p.bounds])
    for w in model.blocked:
        add(60003,"blockage",w.layer,"",[w.bounds])
    groups=defaultdict(list)
    for w in merged(wires):
        groups[w.layer,w.net].append(w.bounds)
    for (layer,net),rectangles in sorted(groups.items()):
        add(model.layers[layer].gds,"wire",layer,net,rectangles)
    for cut in cuts:
        via=model.vias[cut.via]
        add(via.gds,"via",cut.via,cut.net,via.boxes(cut.x,cut.y,cut.array))
    config=kdb.SaveLayoutOptions()
    config.gds2_write_timestamps=False
    layout.write(str(path),config)
    return manifest


def gds_readback(model,path,manifest):
    actual=kdb.Layout()
    actual.read(str(path))
    cell=actual.top_cell()
    if cell is None or any(cell.each_inst()) or abs(actual.dbu-model.units)>1e-12:
        raise ValueError("Unexpected GDS hierarchy or DBU")
    read={}
    for idx in actual.layer_indexes():
        shapes=cell.shapes(idx)
        if shapes.is_empty():
            continue
        info=actual.get_info(idx)
        key=(info.layer,info.datatype)
        if key not in manifest or any(not s.is_box() for s in shapes.each()):
            raise ValueError("Unmapped or nonrectangular GDS geometry")
        read[key]=[box(s.box) for s in shapes.each()]
    if set(read)!=set(manifest):
        raise ValueError("GDS layer/datatype coverage changed")
    wires,cuts=[],[]
    annotations=[]
    regions={name:kdb.Region() for name in (*model.layers,*model.vias)}
    for key,(role,name,net) in manifest.items():
        boxes=read[key]
        if role=="wire":
            if key[0]!=model.layers[name].gds:
                raise ValueError("Unexpected GDS routing layer")
            wires.extend(Wire(net,name,b) for b in boxes)
        elif role=="via":
            via=model.vias[name]
            extent=wrap(boxes)
            x,y=(extent.x0+extent.x1)//2,(extent.y0+extent.y1)//2
            array=next((a for a in via.arrays if sorted(map(coords,via.boxes(x,y,a)))==sorted(map(coords,boxes))),None)
            if array is None or key[0]!=via.gds:
                raise ValueError("GDS via array disagrees with catalog")
            cuts.append(Cut(net,name,x,y,array))
        else:
            annotations.append((role,name,net,sorted(map(coords,boxes))))
        if role in ("wire","via"):
            regions[name]+=kdb.Region([kbox(b) for b in boxes])
    expected=[("die","","",[coords(model.die)])]
    expected.extend(("ip",name,ip["domain"],[coords(ip["box"])]) for name,ip in model.ips.items())
    expected.extend(("port",p.name,p.net,[coords(p.bounds)]) for p in model.ports.values())
    expected.extend(("blockage",w.layer,"",[coords(w.bounds)]) for w in model.blocked)
    if sorted(expected)!=sorted(annotations):
        raise ValueError("GDS ports, IPs, blockages, or die disagree with original input")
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
            "gds_sha256":checksum,"verification":["KLayout GDS and connectivity","SuperLU","ngspice all workloads"],
            "wires":[dict(net=w.net,layer=w.layer,box=coords(w.bounds)) for w in merged(actual)],
            "vias":[{**asdict(c),"cut_boxes":[coords(b) for b in model.vias[c.via].boxes(c.x,c.y,c.array)]}
                    for c in connections]}
