"""Reproduce verified seed, refined and single-cut layouts."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research004.benchmark import archive

from . import synthesize
from .__main__ import export_result


HERE=Path(__file__).parent
POLICIES={"adapted":"Resource refinement","seed":"First feasible layout","uniform":"Uniform widths, single-cut vias"}


def baseline(constraints):
    # Same input limits. The fixed-via baseline voluntarily uses a subset
    # of each declared array catalog.
    copy=deepcopy(constraints)
    copy["optimization_steps"]=0
    for via in copy["vias"].values():
        via["arrays"]=[min(via["arrays"], key=lambda a:a[0]*a[1])]
    return copy


def preview(job,result):
    problem,constraints=job["problem"],job["constraints"]
    electrical=result["electrical"]
    accepted=result["layout"]
    names={node:name for name,node in electrical["ports"].items()}
    nominals={}
    for port in problem["ports"].values():
        if "source_v" in port:
            nominals[port["net"]]=max(port["source_v"],nominals.get(port["net"],0))
    scale=constraints["dbu_um"]
    rectangles=[dict(w,role="metal") for w in accepted["wires"]]
    rectangles += [{"layer":v["via"],"net":v["net"],"box":b,"role":"via"} for v in accepted["vias"] for b in v["cut_boxes"]]
    rectangles += [dict(w,net="keepout",role="obstacle") for w in problem["blockages"]]
    rectangles += [dict(layer=p["layer"],net=p["net"],box=p["box"],role="terminal") for p in problem["ports"].values()]
    scene=dict(dbu_nm=scale*1000,boundary=problem["die"],show_die=True,seams=[],rectangles=rectangles,
               gds=accepted["gds_sha256"][:16]+".gds",
               ip_boxes=[dict(name=name,**ip) for name,ip in problem["ips"].items()],
               nodes=[dict(node,name=names.get(i,f"{node['net']} point {i}"),nominal_v=nominals[node["net"]])
                      for i,node in enumerate(electrical["nodes"])],
               edges=[dict(a=b["a"],b=b["b"],layer=b["layer"],capacity_ma=1000*b["capacity_a"])
                      for b in electrical["branches"]])
    observations={tag:dict(voltage=[round(v,9) or 0 for v in row["voltages_v"]],
                           current_ma=[round(1000*a,8) or 0 for a in row["signed_currents_a"]],
                           delivered_v=round(min(row["delivered_v"].values()),9),
                           loads=[dict(ip=name,voltage=round(v,9),
                                       floor=problem["transfers"][name]["minimum_v"],
                                       margin_mv=round(1000*row["margin_v"][name],6))
                                  for name,v in row["delivered_v"].items()])
                  for tag,row in electrical["scenarios"].items()}
    return scene,observations


def run(output,repeats):
    cases,layouts,files,timings=[],{},{},{}
    for item in sorted((HERE/"examples").glob("*.json")):
        name=item.stem
        job=json.loads(item.read_text())
        problem=job["problem"]
        results=[]
        timings[name]={}
        for method,label in POLICIES.items():
            tech=job["constraints"]
            if method=="seed":
                tech={**tech,"optimization_steps":0}
            elif method=="uniform":
                tech=baseline(tech)
            runs=[synthesize(problem,tech) for _ in range(repeats)]
            row=runs[0]
            key=lambda r:(r["status"],r["solves"],r.get("layout",{}).get("gds_sha256"))
            if any(key(r)!=key(row) for r in runs):
                raise ValueError(f"Nondeterministic synthesis for {name} {method}")
            timings[name][method]={key:median(r.get(key,0) for r in runs)
                                   for key in ("total_s","setup_s","verification_s")}
            status=row["status"]
            result=dict(id=method,label=label,status=status,probes=row["solves"],diagnostics=[
                {k:round(v,9) if type(v) is float else v for k,v in entry.items()} if isinstance(entry,dict) else entry
                for entry in row["diagnostics"]])
            if status=="feasible":
                circuit=row["electrical"]
                layout,observations=preview(job,row)
                with TemporaryDirectory() as work:
                    path=Path(work)/layout["gds"]
                    export_result(problem,tech,row,path)
                    payload=path.read_bytes()
                    if sha256(payload).hexdigest()!=row["layout"]["gds_sha256"]:
                        raise ValueError("GDS round-trip checksum differs")
                    files[layout["gds"]]=payload
                    files[path.with_suffix(".layers.json").name]=path.with_suffix(".layers.json").read_bytes()
                layout_key=layout["gds"].removesuffix(".gds")
                layouts[layout_key]=layout
                result.update(layout=layout_key,observations=observations,
                              area=round(circuit["resources"]["metal_area_dbu2"]*tech["dbu_um"]**2,8),
                              margin_mv=round(1000*circuit["minimum_margin_v"],6),
                              peak_utilization=round(circuit["maximum_utilization"],8),
                              vias=circuit["resources"]["via_cuts"],
                              verification=row["layout"]["verification"],optimization=row["optimization"])
            results.append(result)
        refined,initial,_=results
        if initial["status"]=="feasible":
            if (refined["status"]!="feasible" or refined["area"]>initial["area"] or refined["vias"]>initial["vias"]):
                raise ValueError(f"Refinement failed to preserve the feasible seed for {name}")
        descriptions={
            "area-limited":"The area budget is below the minimum mandatory metal landing.",
            "asymmetric-feed":"Two unequal fixed-current IPs and opposite-rail feeds are routed around a layer obstruction.",
            "dual-domain":"Two isolated domains share a routing resource pool. One IP uses multiple pin pairs with explicit unequal current splits.",
            "upstream-slice":"This fixture shares the placed IP dimensions and per-instance peak loads of the stock and pin-aligned OpenROAD probes.",
            "twelve-ips":"Twelve uneven loads in two domains, two operating workloads and two routing obstacles.",
            "twenty-four-ips":"Twenty-four placed IPs across two domains, with auxiliary return sources and two routing obstacles.",
        }
        cases.append(dict(id=name,explanation=descriptions.get(name,name),
                          scenarios={label:" / ".join(f"{n} {a*1000:g}" for n,a in row.items())+" mA"
                                     for label,row in problem["scenarios"].items()},methods=results))
    output.mkdir(parents=True,exist_ok=True)
    pretty=lambda value:json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+"\n"
    report=dict(schema=1,study="004C",cases=cases,layouts=layouts,default_case="dual-domain",
                note="Each preview comes from a verified upper-metal GDS layout. Node values are DC observations of the supplied workloads.",
                time_note="Median synthesis call on one host. Total includes generation, refinement and independent verification.")
    (output/"results.json").write_text(pretty(report))
    (output/"timings.json").write_text(pretty(dict(methods=timings,repeats=repeats)))
    archive(output/"layouts.zip",files)


def compare_results(expected,reproduced,path=()):
    """Require exact evidence except for one displayed node-voltage step."""
    if expected==reproduced:
        return
    if isinstance(expected,dict) and isinstance(reproduced,dict) and expected.keys()==reproduced.keys():
        for key,value in expected.items():
            compare_results(value,reproduced[key],(*path,key))
        return
    if isinstance(expected,list) and isinstance(reproduced,list) and len(expected)==len(reproduced):
        for index,(left,right) in enumerate(zip(expected,reproduced,strict=True)):
            compare_results(left,right,(*path,index))
        return
    # CHOLMOD can put an exact half-step on different sides of display
    # rounding across architectures. Leave pass/fail and the solver checks exact.
    if (path[-2:-1]==("voltage",) and "observations" in path
            and type(expected) in (float,int) and type(reproduced) in (float,int)
            and isclose(expected,reproduced,abs_tol=1.000001e-9,rel_tol=0)):
        return
    location="/".join(map(str,path))
    raise ValueError(f"Generated integration evidence differs at {location}")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--repeats",type=int,default=1)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    if args.repeats<1:
        parser.error("--repeats must be positive")
    run(args.out,args.repeats)
    if args.check:
        reference=json.loads((HERE/"results.json").read_text())
        generated=json.loads((args.out/"results.json").read_text())
        compare_results(reference,generated)
        with ZipFile(args.out/"layouts.zip") as a,ZipFile(HERE/"layouts.zip") as b:
            if a.namelist()!=b.namelist() or any(a.read(n)!=b.read(n) for n in a.namelist()):
                raise SystemExit("Generated integration GDS differs")


if __name__=="__main__":
    main()
