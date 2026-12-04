# Chip-integration PDN generator

This package implements the algorithm-first scope of [Issue #7](https://github.com/YongkaiZHANG/yongkaizhang.github.io/issues/7). The input is an existing IP placement and its power contract. Output is a verified route or a failure diagnostic. The original 8.88 µm tile experiment, source and results are archived at [90a7408](https://github.com/YongkaiZHANG/yongkaizhang.github.io/tree/90a7408d072d7ce58ddb766b52751d1f2a182c98/research/adaptive-power-grid/research004c).

## Run

From `research/adaptive-power-grid`:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
# Install SuiteSparse development headers and ngspice through the OS package manager.
python -m pip install -r research003/requirements.txt -r research004/requirements.txt
OPENBLAS_NUM_THREADS=1 python -m research004c research004c/examples/dual-domain.json --out result.json --gds result.gds
```

Callable Python interface:

```python
import json
from pathlib import Path
from research004c import synthesize

job = json.loads(Path("research004c/examples/dual-domain.json").read_text())
result = synthesize(job["problem"], job["constraints"])
```

The example is intentionally synthetic. It borrows upper-metal names and public-style dimensions, and supplies explicit geometry, GDS mapping and electrical assumptions. All current limits are synthetic current-capacity proxies. A process label never supplies hidden parameters.

## Input and output contract

Both records use `version: 1`. Every geometry coordinate and rule dimension is an integer DBU. Amps, volts and ohms are explicit. Unsupported fields are rejected, including rule keywords beyond the implemented subset.

| Input | Meaning |
| --- | --- |
| `problem.die`, `ips` | Positive-area die and nonoverlapping fixed IP rectangles. Each IP names its power domain. |
| `domains`, `ports` | Named supply and return rails. Explicitly repeat a return net to share it. A port has `box`, `layer`, `net` and either `ip` or `source_v`. Ports use their exact rectangular centers as routing access points. Same-layer touching pin polygons and foreign-rail pin spacing violations are rejected. Each pin must make positive-area contact with exactly one centered same-net strip on its declared layer. The caller supplies ideal source voltage and multiple allowed source ports as needed. |
| `transfers`, `scenarios` | Each transfer declares a supply/return pin pair on one IP and a differential voltage floor. Each scenario supplies one nonnegative current in amperes per transfer. Separate pin pairs require separate specified transfers. |
| `blockages` | Layer-specific rectangles. Add macro over-route restrictions or routing reservations here, separately from the IP outline. |
| `constraints.layers` | Ordered stack of eligible layers. Each specifies direction, an explicit `gds: [layer, datatype]` stream pair, track pitch/phase, width catalog, minimum spacing, sheet resistance in Ω/sq and capacity in A/µm. Explicit eligibility comes from the input. The supplied examples use upper metals M9 and M10. The current geometry family requires adjacent layers at vias to be orthogonal and maximum width plus spacing to fit the pitch. |
| `constraints.vias` | Named adjacent-layer transitions with square cut size, cut spacing, two enclosure margins, arrays in columns and rows, resistance in Ω per cut, capacity in A per cut and an explicit `gds: [layer, datatype]` stream pair. Both landing rectangles must cover the entire enclosed array. Current sharing follows equal resistance and equipotential contact cross-sections, with each cut checked independently. |
| Other constraints | `dbu_um`, `manufacturing_grid`, `max_metal_area` in DBU², optional `per_layer_area` budgets in DBU², `max_via_cuts`, `capacity_derating`, route `attempts`, optional `max_nodes` and `optimization_steps` (default 48, zero returns the verified seed), and required `provenance`. |

A feasible result provides checked metal rectangles and per-cut geometry, connectivity evidence, all-scenario node voltages and signed branch currents, utilization, positive or zero constraint margins, area and cut counts, and generation/verification timings. On verified success the CLI can emit top-level routing GDS and a schema 2 `.layers.json` sidecar. Every metal and cut polygon is on the physical pair named by the technology, independent of the rail and instance. The sidecar holds rail identities, original placed pin polygons and layers, blockages, die/IP boundaries, via array membership and the stream SHA-256. Compose the route-only stream with the existing placed IP implementation at its original DBU and transform. An integer `gds` remains accepted in version 1 input and maps to datatype 0. Pairs must be unique across the technology. Other statuses are `invalid-input`, `search-exhausted`, and `proven-infeasible` within the declared route family. The latter is currently used only when the resource budget fails a conservative mandatory landing bound. An empty graph, exhausted route choice, or budget cutoff does not prove infeasibility.

## Algorithm and validation

The generator constructs the input's horizontal and vertical track graph. For each tested legal width and via-array choice, it masks candidate tracks against real blockages, other-rail pads, and previously occupied resources. SciPy sparse Dijkstra links placed pins and explicit sources on every rail. The generator tries the declared rail order and its reverse. It solves unique candidates using the existing sparse CHOLMOD backend until it finds an independently verified seed. Bounded refinement then tries area-weighted Dijkstra replacement paths for one rail at a time, keeping other rails fixed. It also tries smaller via arrays and narrowing whole straight strips. A move must reduce metal area or number of cuts while keeping both metrics at or below their prior values. Each accepted move passes the same rules and all workload limits. The final candidate is independently verified again, with the verified seed as a fallback. This greedy search provides no global optimum guarantee.

KLayout merges same-net straight strips and checks that every actual stream polygon matches the declared physical pair and sidecar rectangle. Its connectivity extraction uses unlabeled regions of the stream metal, via cuts and original conductive pin polygons. Missing, ambiguous and wrong-layer contacts fail before electrical acceptance. The circuit uses ideal terminal cross-sections at the supported centered contacts and does not model resistance inside an IP or its pins. The geometry drives a fresh SuperLU solution. ngspice independently checks the voltages and currents for all workload columns. The supported geometry uses rectangular unidirectional strips, constant per-layer spacing, centered pins and ideal via contact cross-sections. Slotting, width-dependent foundry DRC, jogs or arbitrary polygon rules, density, package models, thermal behavior, internal IP EM/IR and signoff decks remain outside this contract.

## Reproduce the comparison

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest research004c.test_integration
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research004c.benchmark_integration --out /tmp/chip-pdn --repeats 3 --check
```

Reproduction requires exact GDS and sidecar bytes, and exact JSON geometry, decisions and metrics. The displayed node-voltage samples may differ by one 1 nV serialization step between arithmetic platforms. Independent electrical tolerances and feasibility criteria apply before serialization. Timing is the median of three synthesis calls in one Python process, excluding interpreter and library startup. It includes graph setup, generation, refinement and verification. Probes count CHOLMOD invocations. Independent SuperLU and ngspice checks are charged to verification time. The three policies use identical physical and workload limits. The single-cut baseline restricts the allowed via arrays and stops at its first feasible result. The seed retains the full input catalogs and disables refinement.

| Synthetic fixture | Seed → refined metal (µm²) | Seed → refined cuts | Final minimum voltage margin | Final peak capacity | Seed → refined total (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Asymmetric feed | 373.44 → 239.64 | 14 → 10 | +51.139 mV | 92.88% | 116 → 219 |
| Dual domain | 563.52 → 450.72 | 16 → 14 | +48.444 mV | 81.53% | 268 → 373 |
| OpenROAD slice | 78.24 → 78.24 | 4 → 4 | +52.333 mV | 92.88% | 33 → 37 |
| 12 IPs | 854.88 → 854.88 | 12 → 12 | +39.017 mV | 77.63% | 133 → 172 |
| 24 IPs | 5363.20 → 5220.00 | 24 → 20 | +37.732 mV | 72.18% | 3913 → 4184 |

The width/array generator verified all five routable inputs. The single-cut policy passed the OpenROAD slice and 12-IP case and exhausted the remaining searches. Both resource policies reject the area-stress fixture by the mandatory landing bound. The published fixtures show resource savings from width and via moves. The comparison fixtures kept their seed paths. In a separate keepout-removal regression, refinement accepts a replacement rail path and then resizes the route, reducing verified area from 402.56 to 196.12 µm² and cuts from 14 to 8. This is a targeted ECO example. Lower resource use can reduce current and voltage headroom. There is no measured reduction in engineer-active time, signoff iterations or closure time.

## Reuse decisions

- **OpenROAD PDNGEN and PDNSim.** The pinned executable probe tests two global recipes and an explicit macro recipe. The stock and pin-aligned recipes share the die, placed IPs, terminal geometry and peak loads with `examples/upstream-slice.json`. Both global recipes left the four power pins disconnected. The macro recipe widens the two synthetic IPs and uses cell-specific M10 access stripes, plus a separate M11 global trunk and explicit `M9–M10` and `M10–M11` via connections. PDNGEN emitted connected VDD and VSS networks. PDNSim reported 1.460 mV worst VDD drop, 1.526 mV worst return rise, and 0.900 mA maximum branch current on each rail. The filter's delivered voltage from the two pin reports is 0.997014 V. This is evidence that PDNGEN can serve as a reusable backend when the technology and macro-access recipe fit. The macro recipe has different pin widths, source coordinates and an added upper routing layer. Its numeric results are a capability demonstration. [Executable probe and outputs](https://github.com/YongkaiZHANG/yongkaizhang.github.io/actions/runs/47436768944) · [PDNGEN source](https://github.com/The-OpenROAD-Project/OpenROAD/tree/c70861bc97875d285043c12d6167deb93fd2fc08/openroad/pdn) · [PDNSim source](https://github.com/The-OpenROAD-Project/OpenROAD/tree/c70861bc97875d285043c12d6167deb93fd2fc08/openroad/psm)
- **OpeNPDN.** Source review at `709db464e7bfea64ada924a762819f3fbe968b97` found template elimination and simulated annealing over predefined regions and one VDD/current map. The model's inputs and output template IDs cannot directly represent this paired, named-rail, multi-workload geometry contract. The original data carry separate Nangate45 terms. The upstream IR solver ran on a 2,284-node shipped-parameter grid with two sampled loads and one 1.1 V source, reporting 5.868 mV worst drop. That run only demonstrates executable solver capability. No upstream source or fixture data are redistributed. [OpeNPDN source and license](https://github.com/The-OpenROAD-Project/OpeNPDN/tree/709db464e7bfea64ada924a762819f3fbe968b97)
- **SuiteSparse, SciPy, KLayout, ngspice.** Used directly through the pinned Python dependencies, native libraries and CLI. A two-binary-variable SciPy MILP smoke test confirmed HiGHS returns the expected optimum. HiGHS provides bounded reference capability through SciPy. This initial solver has no matched MILP formulation, and sparse Dijkstra suffices for its fixed track graph. [SuiteSparse](https://github.com/DrTimothyAldenDavis/SuiteSparse) · [SciPy MILP](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) · [KLayout extraction](https://www.klayout.de/doc-qt5/code/class_LayoutToNetlist.html) · [ngspice](https://ngspice.sourceforge.io/docs.html)
