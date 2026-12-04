from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import synthesize
from .__main__ import export_result
from .benchmark_integration import baseline
from .integration import parse
from .verify_integration import gds_readback, spice


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=Path(__file__).parent/"examples"
        cls.job=json.loads((cls.root/"dual-domain.json").read_text())
        cls.result=synthesize(**cls.job)

    def test_external_input_routes_all_pins_and_workloads(self):
        r=self.result
        self.assertEqual(r["status"],"feasible",r["diagnostics"])
        self.assertEqual(set(r["electrical"]["ports"]),set(self.job["problem"]["ports"]))
        self.assertEqual(set(r["electrical"]["scenarios"]),{"capture","stream"})
        self.assertEqual({w["layer"] for w in r["layout"]["wires"]},{"M9","M10"})
        self.assertTrue(any(v["array"]!=(1,1) for v in r["layout"]["vias"]))
        self.assertLessEqual(r["electrical"]["maximum_utilization"],1)
        self.assertGreaterEqual(r["electrical"]["minimum_margin_v"],0)

    def test_named_upper_layers_are_configurable(self):
        job=json.loads((self.root/"asymmetric-feed.json").read_text())
        for p in job["problem"]["ports"].values():
            p["layer"]="GLOBAL_H"
        for m in job["problem"]["blockages"]:
            m["layer"]="GLOBAL_H"
        tech=job["constraints"]
        tech["layers"]=dict(zip(("GLOBAL_H","GLOBAL_V"),tech["layers"].values(),strict=True))
        tech["vias"]["V9"]["layers"]=["GLOBAL_H","GLOBAL_V"]
        self.assertEqual(synthesize(**job)["status"],"feasible")

    def test_baseline_exhaustion_and_area_proof_are_distinct(self):
        r=synthesize(self.job["problem"],baseline(self.job["constraints"]))
        self.assertEqual(r["status"],"search-exhausted")
        proof=synthesize(**json.loads((self.root/"area-limited.json").read_text()))
        self.assertEqual(proof["status"],"proven-infeasible")
        self.assertEqual(proof["solves"],0)

    def test_rejects_missing_or_unsupported_engineering_inputs(self):
        for edit in ("scenario","spacing","density","source"):
            job=deepcopy(self.job)
            if edit=="scenario": del job["problem"]["scenarios"]["capture"]["sensor_b"]
            if edit=="spacing": job["constraints"]["layers"]["M9"]["spacing"]=-20
            if edit=="density": job["constraints"]["layers"]["M9"]["density"]=.9
            if edit=="source": del job["problem"]["ports"]["core_return"]
            with self.subTest(edit=edit):
                self.assertEqual(synthesize(**job)["status"],"invalid-input")

    def test_second_workload_requires_fresh_spice_output(self):
        model=parse(**self.job)
        circuit=self.result["electrical"]
        first=next(iter(model.scenarios))
        sample=circuit["scenarios"][first]["voltages_v"]
        second=next(name for name in model.scenarios if name!=first)
        with patch("research004c.verify_integration.subprocess.run") as run:
            def write_first(*args, cwd, **kwargs):
                if run.call_count==1:
                    (cwd/"result.dat").write_text("0 "+" ".join(map(str,sample)))
            run.side_effect=write_first
            with self.assertRaisesRegex(ValueError,f"verification unavailable in {second}"):
                spice(model,circuit)
        self.assertEqual(run.call_count,2)

    def test_gds_bindings_reject_moved_blockage(self):
        with TemporaryDirectory() as tmp:
            gds=Path(tmp)/"design.gds"
            export_result(**self.job,result=self.result,destination=gds)
            sidecar=json.loads(gds.with_suffix(".layers.json").read_text())
            manifest={(r["layer"],r["datatype"]):(r["role"],r["name"],r["net"]) for r in sidecar}
            changed=deepcopy(self.job)
            changed["problem"]["blockages"][0]["box"][0]-=1
            with self.assertRaisesRegex(ValueError,"original input"):
                gds_readback(parse(**changed),gds,manifest)


if __name__=="__main__":
    unittest.main()
