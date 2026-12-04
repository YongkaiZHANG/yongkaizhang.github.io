"""Common multi-rail DC extraction, sparse solution, and topology/voltage oracles."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import klayout.db as kdb
import numpy as np

from research003.solver import Backend, Graph, System

from .fixture import DERATING, PROFILE, UM, VIA_AMP, VIA_OHMS
from .physical import centerline


@dataclass(frozen=True, order=True)
class Node:
    layer: str
    x: int
    y: int
    net: str


@dataclass(frozen=True)
class Edge:
    a: Node
    b: Node
    resistance: Fraction
    capacity: Fraction
    layer: str
    track: int


@dataclass(frozen=True)
class Network:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    ports: dict[str, Node]


def extract(fixture, physical):
    """Split uniform strips at actual pins and cut centers."""
    contacts=defaultdict(set)
    ports={}
    edges=[]

    def attach(layer,x,y,net,box=None):
        def match(m):
            if m.layer!=layer:
                return False
            fixed,lo,hi=centerline(m)
            coord,pos=(y,x) if layer=="M1" else (x,y)
            return fixed==coord and lo<pos<hi and (box is None or m.box.contains(box))
        hits=[m for m in physical.metals if match(m)]
        if len(hits)!=1 or hits[0].net!=net:
            raise ValueError(f"Open, ambiguous or shorted terminal/cut: {net} {layer} ({x},{y})")
        node=Node(layer,x,y,net)
        contacts[hits[0]].add(node)
        return node

    for p in fixture.pins:
        b=p.box
        if (b.x0+b.x1)%2 or (b.y0+b.y1)%2:
            raise ValueError("Contact center off the manufacturing grid")
        x,y=(b.x0+b.x1)//2,(b.y0+b.y1)//2
        ports[p.name]=attach(p.layer,x,y,p.net,b)
    if len(set(ports.values()))!=len(ports):
        raise ValueError("Duplicate physical terminal")
    for via in physical.vias:
        b,=via.cuts(PROFILE)
        x,y=(b.x0+b.x1)//2,(b.y0+b.y1)//2
        a,c=[attach(layer,x,y,via.net,b) for layer in ("M1","M2")]
        edges.append(Edge(a,c,VIA_OHMS,VIA_AMP*DERATING,"V1",0))
    for m in physical.metals:
        if not contacts[m]:
            raise ValueError("Unattached metal strip")
        nodes=sorted(contacts[m])
        width=m.box.width if m.layer=="M1" else m.box.length
        sheet=Fraction(PROFILE.rule(m.layer,"sheet_resistance_ohms"))
        cap=Fraction(PROFILE.rule(m.layer,"metal_current_a_per_dbu"))*width*DERATING
        fixed,*_=centerline(m)
        for a,b in zip(nodes,nodes[1:]):
            length=abs(b.x-a.x)+abs(b.y-a.y)
            edges.append(Edge(a,b,sheet*length/width,cap,m.layer,fixed))
    return Network(tuple(sorted(set(ports.values())|{n for e in edges for n in (e.a,e.b)})),
                   tuple(sorted(edges,key=lambda e:(e.a,e.b))),ports)


def independent_connectivity(network, regions):
    """Use physical KLayout regions with no net-label filtering."""
    extractor=kdb.LayoutToNetlist("TILED_PDN",float(UM))
    for layer,region in regions.items():
        extractor.register(region,layer)
        extractor.connect(region)
    extractor.connect(regions["M1"],regions["V1"])
    extractor.connect(regions["M2"],regions["V1"])
    extractor.extract_netlist()
    clusters=[]
    for node in network.nodes:
        hit=extractor.probe_net(regions[node.layer],kdb.Point(node.x,node.y))
        if hit is None:
            raise ValueError("KLayout probe without electrical conductor")
        clusters.append(hit.cluster_id)
    for (a,ac),(b,bc) in combinations(zip(network.nodes,clusters,strict=True),2):
        if (ac==bc)!=(a.net==b.net):
            raise ValueError("KLayout found a physical open or short")


def model(fixture,network):
    index={node:i for i,node in enumerate(network.nodes)}
    j=np.zeros((len(index),len(fixture.scenarios_ua)))
    rows=[]
    for i,load in enumerate(fixture.loads):
        positive,negative=[index[network.ports[p]] for p in (load.positive,load.negative)]
        amps=np.array([v[i] for _,v in fixture.scenarios_ua])*1e-6
        j[positive]-=amps
        j[negative]+=amps
        rows.append((positive,negative))
    if not np.allclose(j.sum(axis=0),0.,rtol=0.,atol=1e-15):
        raise ValueError("Workload injections do not conserve current")
    sources=tuple((index[network.ports[pin.name]],(float(v),)*j.shape[1]) for pin,v in fixture.sources)
    graph=Graph(tuple((index[e.a],index[e.b]) for e in network.edges),tuple(map(tuple,j)),sources)
    return graph, np.array([float(1/e.resistance) for e in network.edges]), np.array(rows)


def metrics(fixture,network,state,rows):
    delivered=state.voltage[rows[:,0]]-state.voltage[rows[:,1]]
    margin=delivered-np.array([float(load.minimum_v) for load in fixture.loads])[:,None]
    utilization=np.abs(state.current)/np.array([float(e.capacity) for e in network.edges])[:,None]
    if not np.isfinite(margin).all() or not np.isfinite(utilization).all():
        raise ValueError("Non-finite electrical observation")
    return delivered,margin,utilization


def spice(fixture,network,scenario):
    graph,_,_=model(fixture,network)
    _,values=fixture.scenarios_ua[scenario]
    lines=["Research 004C multi-IP DC reference"]
    net=lambda i:f"n{i+1}"
    for i,(u,v) in enumerate(graph.ends):
        lines.append(f"R{i} {net(u)} {net(v)} {float(network.edges[i].resistance):.17g}")
    for k,(i,v) in enumerate(graph.sources):
        lines.append(f"V{k} {net(i)} 0 {v[scenario]:.17g}")
    for i,load in enumerate(fixture.loads):
        p,n=[network.nodes.index(network.ports[key]) for key in (load.positive,load.negative)]
        lines.append(f"I{i} {net(p)} {net(n)} {values[i]*1e-6:.17g}")
    lines+=[".control","set numdgt=16","set wr_singlescale","op",
            "wrdata result.dat "+ " ".join(f"v({net(i)})" for i in range(len(network.nodes))),
            "quit",".endc",".end"]
    with TemporaryDirectory() as tmp:
        path=Path(tmp)
        (path/"model.cir").write_text("\n".join(lines)+"\n")
        subprocess.run(["ngspice","-b","model.cir"],cwd=path,check=True,capture_output=True,timeout=30)
        voltage=np.array([float(v) for v in (path/"result.dat").read_text().split()][1:])
    current=np.array([(voltage[u]-voltage[v])/float(e.resistance)
                      for (u,v),e in zip(graph.ends,network.edges,strict=True)])
    return voltage,current


def adjoint(system,state,rows,ip,scenario):
    """Derivative of V(IP+)−V(IP−) with respect to each physical conductance."""
    selector=np.zeros(len(system.J))
    selector[rows[ip,0]],selector[rows[ip,1]]=1.,-1.
    dual=state.factor.solve_A(selector[system.free])
    return -(system.A@dual)*(system.B@state.voltage[:,scenario])
