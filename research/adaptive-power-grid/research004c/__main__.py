"""Generate verified JSON and, optionally, the matching GDS."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from research004.catalog import Box

from .integration import Cut, Wire, parse, synthesize
from .verify_integration import write_gds


def export_result(problem, constraints, result, destination):
    if result["status"]!="feasible":
        raise ValueError("A verified feasible result is required for GDS export")
    model=parse(problem,constraints)
    layout=result["layout"]
    wires=tuple(Wire(w["net"],w["layer"],Box(*w["box"])) for w in layout["wires"])
    cuts=tuple(Cut(v["net"],v["via"],v["x"],v["y"],tuple(v["array"])) for v in layout["vias"])
    manifest=write_gds(model,wires,cuts,destination)
    checksum=sha256(destination.read_bytes()).hexdigest()
    if checksum!=layout["gds_sha256"]:
        raise ValueError("Exported GDS differs from the verified layout")
    manifest["gds_sha256"]=checksum
    destination.with_suffix(".layers.json").write_text(json.dumps(manifest,indent=2)+"\n")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--gds",type=Path)
    args=parser.parse_args()
    try:
        job=json.loads(args.input.read_text())
        problem,constraints=job["problem"],job["constraints"]
    except (OSError,ValueError,TypeError,KeyError) as error:
        result={"status":"invalid-input","diagnostics":[str(error)]}
    else:
        result=synthesize(problem,constraints)
        if args.gds and result["status"]=="feasible":
            export_result(problem,constraints,result,args.gds)
    rendered=json.dumps(result,indent=2,allow_nan=False)+"\n"
    if args.out:
        args.out.write_text(rendered)
    else:
        print(rendered,end="")
    return 0 if result["status"]=="feasible" else 2


if __name__=="__main__":
    raise SystemExit(main())
