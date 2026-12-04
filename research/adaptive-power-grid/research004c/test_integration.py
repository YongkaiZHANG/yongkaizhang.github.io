from copy import deepcopy
import json

import klayout.db as kdb
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import synthesize
from .__main__ import export_result
from .benchmark_integration import baseline, compare_results
from .integration import Cut, Wire, coordinates, improve, parse
from research004.catalog import Box
from .verify_integration import evaluate, gds_check, gds_readback, spice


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

    def test_foreign_pin_overlap_with_distinct_centers_is_rejected(self):
        job=deepcopy(self.job)
        ports=job["problem"]["ports"]
        ports["sensor_a-"]["box"]=[1220,620,1280,1180]
        ports["sensor_a+"]["box"]=[1200,1170,1300,1830]
        job["problem"]["ips"]["sensor"]["box"][3]=1840
        result=synthesize(**job)
        self.assertEqual(result["status"],"invalid-input")
        self.assertIn("foreign-net pin",result["diagnostics"][0])

    def test_missing_pin_contact_cannot_be_supplied_by_pin_polygon_alone(self):
        model=parse(**self.job)
        route=self.result["layout"]
        pin=model.ports["io_feed"]
        wires=[Wire(w["net"],w["layer"],Box(*w["box"])) for w in route["wires"]]
        wires=[w for w in wires if w.layer!=pin.layer or not w.bounds.contains(pin.bounds)]
        cuts=[Cut(v["net"],v["via"],v["x"],v["y"],tuple(v["array"])) for v in route["vias"]]
        cuts=[c for c in cuts if c.net!=pin.net]
        with self.assertRaisesRegex(ValueError,"missing or ambiguous conductive pin contact"):
            gds_check(model,wires,tuple(cuts),self.result["electrical"])

    def test_physical_gds_pairs_are_net_independent(self):
        job=deepcopy(self.job)
        job["constraints"]["layers"]["M9"]["gds"]=[9,2]
        job["constraints"]["layers"]["M10"]["gds"]=[9,3]
        result=synthesize(**job)
        self.assertEqual(result["status"],"feasible")
        with TemporaryDirectory() as tmp:
            gds=Path(tmp)/"design.gds"
            export_result(**job,result=result,destination=gds)
            sidecar=json.loads(gds.with_suffix(".layers.json").read_text())
            self.assertEqual(sidecar["physical_layers"],{"M9":[9,2],"M10":[9,3],"V9":[20,0]})
            self.assertGreater(len({row["net"] for row in sidecar["metal"] if row["layer"]=="M9"}),1)
            layout=kdb.Layout()
            layout.read(str(gds))
            self.assertCountEqual([(li.layer,li.datatype) for li in layout.layer_infos()],[(9,2),(9,3),(20,0)])
            wrong=deepcopy(sidecar)
            wrong["fixture"]["pins"]["io_feed"]["layer"]="M10"
            with self.assertRaisesRegex(ValueError,"original input"):
                gds_readback(parse(**job),gds,wrong)
            wrong=deepcopy(sidecar)
            wrong["physical_layers"]["M9"]=[9,3]
            with self.assertRaisesRegex(ValueError,"original input"):
                gds_readback(parse(**job),gds,wrong)
            job["constraints"]["layers"]["M10"]["gds"]=[9,2]
            self.assertEqual(synthesize(**job)["status"],"invalid-input")

    def test_verified_seed_is_preserved_and_local_moves_save_resources(self):
        job=deepcopy(self.job)
        job["constraints"]["optimization_steps"]=0
        seed=synthesize(**job)
        result=self.result
        self.assertEqual(seed["layout"]["gds_sha256"],result["seed"]["gds_sha256"])
        self.assertLess(result["electrical"]["resources"]["metal_area_dbu2"],
                        seed["electrical"]["resources"]["metal_area_dbu2"])
        self.assertLess(result["electrical"]["resources"]["via_cuts"],
                        seed["electrical"]["resources"]["via_cuts"])
        self.assertGreaterEqual(result["electrical"]["minimum_margin_v"],0)
        self.assertLessEqual(result["electrical"]["maximum_utilization"],1)

    def test_alternative_path_reclaims_space_after_keepout_removal(self):
        job=json.loads((self.root/"asymmetric-feed.json").read_text())
        restricted=deepcopy(job)
        restricted["problem"]["blockages"].append({"layer":"M9","box":[1480,880,1520,920]})
        restricted["constraints"]["optimization_steps"]=0
        seed=synthesize(**restricted)
        self.assertEqual(seed["status"],"feasible")
        model=parse(**job)
        wires=tuple(Wire(w["net"],w["layer"],Box(*w["box"])) for w in seed["layout"]["wires"])
        cuts=tuple(Cut(v["net"],v["via"],v["x"],v["y"],tuple(v["array"])) for v in seed["layout"]["vias"])
        initial=evaluate(model,wires,cuts)
        proposal=seed["diagnostics"][-1]
        new_wires,new_cuts,result,record=improve(model,coordinates(model),wires,cuts,initial,
                                                proposal["width_choice"],proposal["array_choice"])
        self.assertIn("alternate path",record["accepted"])
        self.assertLess(result["resources"]["metal_area_dbu2"],initial["resources"]["metal_area_dbu2"])
        self.assertLessEqual(result["resources"]["via_cuts"],initial["resources"]["via_cuts"])
        gds_check(model,new_wires,new_cuts,result)

    def test_reproduction_tolerates_only_one_serialized_node_voltage_step(self):
        saved={"observations":{"burst":{"voltage":[0.799336112],"delivered_v":0.799336112}},
               "layout":"route-a"}
        current=deepcopy(saved)
        current["observations"]["burst"]["voltage"][0]=0.799336113
        compare_results(saved,current)
        current["observations"]["burst"]["voltage"][0]=0.799336114
        with self.assertRaisesRegex(ValueError,"voltage"):
            compare_results(saved,current)
        current["observations"]["burst"]["voltage"][0]=0.799336112
        current["observations"]["burst"]["delivered_v"]=0.799336113
        with self.assertRaisesRegex(ValueError,"delivered_v"):
            compare_results(saved,current)

    def test_gds_bindings_reject_moved_blockage(self):
        with TemporaryDirectory() as tmp:
            gds=Path(tmp)/"design.gds"
            export_result(**self.job,result=self.result,destination=gds)
            sidecar=json.loads(gds.with_suffix(".layers.json").read_text())
            changed=deepcopy(self.job)
            changed["problem"]["blockages"][0]["box"][0]-=1
            with self.assertRaisesRegex(ValueError,"original input"):
                gds_readback(parse(**changed),gds,sidecar)


if __name__=="__main__":
    unittest.main()
