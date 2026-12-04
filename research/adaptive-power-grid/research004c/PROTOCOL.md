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

The example is intentionally synthetic. It borrows upper-metal names and public-style dimensions, and supplies explicit geometry and electrical assumptions. All current limits are synthetic current-capacity proxies. A process label never supplies hidden parameters.

## Input and output contract

Both records use `version: 1`. Every geometry coordinate and rule dimension is an integer DBU. Amps, volts and ohms are explicit. Unsupported fields are rejected, including rule keywords beyond the implemented subset.

| Input | Meaning |
| --- | --- |
| `problem.die`, `ips` | Positive-area die and nonoverlapping fixed IP rectangles. Each IP names its power domain. |
| `domains`, `ports` | Named supply and return rails. Explicitly repeat a return net to share it. A port has `box`, `layer`, `net` and either `ip` or `source_v`. Ports use their exact rectangular centers as routing access points. The caller supplies ideal source voltage and multiple allowed source ports as needed. |
| `transfers`, `scenarios` | Each transfer declares a supply/return pin pair on one IP and a differential voltage floor. Each scenario supplies one nonnegative current in amperes per transfer. Separate pin pairs require separate specified transfers. |
| `blockages` | Layer-specific rectangles. Add macro over-route restrictions or routing reservations here, separately from the IP outline. |
| `constraints.layers` | Ordered stack of eligible layers. Each specifies direction, GDS number, track pitch/phase, width catalog, minimum spacing, sheet resistance in Ω/sq and capacity in A/µm. Explicit eligibility comes from the input. The supplied examples use upper metals M9 and M10. The current geometry family requires adjacent layers at vias to be orthogonal and maximum width plus spacing to fit the pitch. |
| `constraints.vias` | Named adjacent-layer transitions with square cut size, cut spacing, two enclosure margins, arrays in columns and rows, resistance in Ω per cut and capacity in A per cut. Both landing rectangles must cover the entire enclosed array. Current sharing follows equal resistance and equipotential contact cross-sections, with each cut checked independently. |
| Other constraints | `dbu_um`, `manufacturing_grid`, `max_metal_area` in DBU², optional `per_layer_area` budgets in DBU², `max_via_cuts`, `capacity_derating`, route `attempts`, optional `max_nodes`, and required `provenance`. |

A feasible result provides checked metal rectangles and per-cut geometry, connectivity evidence, all-scenario node voltages and signed branch currents, utilization, positive or zero constraint margins, area and cut counts, and generation/verification timings. If requested, the CLI emits GDS and a layer/datatype sidecar on verified success. The result identifies the GDS bytes by SHA-256. Other statuses are `invalid-input`, `search-exhausted`, and `proven-infeasible` within the declared route family. The latter is currently used only when the resource budget fails a conservative mandatory landing bound. An empty graph, exhausted route choice, or budget cutoff does not prove infeasibility.

## Algorithm and validation

The generator constructs the input's horizontal and vertical track graph. For each tested legal width and via-array choice, it masks candidate tracks against real blockages, other-rail pads, and previously occupied resources. SciPy sparse Dijkstra links placed pins and explicit sources on every rail. The generator tries the declared rail order and its reverse. It solves unique candidates using the existing sparse CHOLMOD backend, returning the first independently verified design. Search is bounded and deterministic. It uses no implicit tile grid or per-IP equal-current split.

KLayout merges same-net straight strips, reads back real GDS rectangles, verifies the declared geometry subset and tests connectivity independently of assigned rail labels. Its geometry drives a fresh SuperLU solution. ngspice independently checks the voltages and currents for all workload columns. The supported geometry uses rectangular unidirectional strips, constant per-layer spacing, centered pins and ideal via contact cross-sections. Slotting, width-dependent foundry DRC, jogs or arbitrary polygon rules, density, package models, thermal behavior, internal IP EM/IR and signoff decks remain outside this contract.

## Reproduce the comparison

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest research004c.test_integration
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research004c.benchmark_integration --out /tmp/chip-pdn --repeats 3 --check
```

The JSON and uncompressed GDS archive entries are reconciled on reproduction. Timing is recorded separately as a median of cold runs. The comparison uses the same declared fixture limits and independent checks. The uniform baseline exercises the previous single-cut-via sizing restriction on the same input-driven router. It keeps the width ladder and voluntarily tests only the smallest array. The earlier tiled algorithm had a different physical candidate family, fabricated low-metal geometry and tied workloads, so its archived times and areas are unsuitable for a matched comparison. The script records algorithm time, not engineer-active time. There is no measured reduction in manual work, signoff iterations or closure time. The executable workflow removes the need to manually provide a stripe for every connection on the included fixtures.

| Synthetic fixture | Width and array search | Single-cut baseline | Worst voltage margin | Peak capacity | Metal / cuts | Total / independent verification |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Asymmetric feed | Feasible | Search exhausted | +51.367 mV | 57.28% | 373.44 µm² / 14 | 165 / 84 ms |
| Dual domain | Feasible | Search exhausted | +49.318 mV | 54.18% | 563.52 µm² / 16 | 316 / 69 ms |
| OpenROAD slice | Feasible | Feasible, same layout | +52.333 mV | 92.88% | 78.24 µm² / 4 | 33 / 29 ms |
| Area limited | Mandatory area bound fails | Mandatory area bound fails | — | — | — | <1 ms / — |

The three routable synthetic fixtures yielded 3/3 accepted designs with array search and 1/3 under the single-cut restriction. The bound stress case is reported separately. These small fixtures establish comparison behavior for the declared model. Runtime varies by host.

## Reuse decisions

- **OpenROAD PDNGEN and PDNSim.** The pinned executable probe in `upstream/` uses synthetic LEF/DEF for placed macros and upper-metal stripes. See the GitHub Actions artifact for actual output and logs. The source accepts domain and macro-grid configuration, explicit stripe width/pitch, via constraints and obstructions. PDNSim provides per-net DC analysis and SPICE export. The pin-aligned recipe and `examples/upstream-slice.json` share die and IP rectangles, power-pin shapes, source centers, peak loads, layer geometry and resistance parameters. Per-cut ampacity, closed supply/return load pairs and resource acceptance remain specific to the standalone analysis. Both the stock and pin-aligned recipes generated DEF metal on both rails. PDNSim identified all four disconnected macro power pins and rejected both rails with `PSM-0069` before an electrical result. The pin-aligned DEF shows that stripes were clipped at the macro-pin obstructions. These recipes therefore have no valid IR/EM margin or timing comparison against an accepted layout. A macro-specific PDN recipe is a separate integration path. [Executable probe and outputs](https://github.com/YongkaiZHANG/yongkaizhang.github.io/actions/runs/47379095083) [PDNGEN source](https://github.com/The-OpenROAD-Project/OpenROAD/tree/c70861bc97875d285043c12d6167deb93fd2fc08/openroad/pdn) · [PDNSim source](https://github.com/The-OpenROAD-Project/OpenROAD/tree/c70861bc97875d285043c12d6167deb93fd2fc08/openroad/psm)
- **OpeNPDN.** Source review at `709db464e7bfea64ada924a762819f3fbe968b97` found template elimination and simulated annealing over predefined regions and one VDD/current map. The model's inputs and output template IDs cannot directly represent this paired, named-rail, multi-workload geometry contract. The original data carry separate Nangate45 terms. The upstream IR solver ran on a 2,284-node shipped-parameter grid with two sampled loads and one 1.1 V source, reporting 5.868 mV worst drop. That run only demonstrates executable solver capability. No upstream source or fixture data are redistributed. [OpeNPDN source and license](https://github.com/The-OpenROAD-Project/OpeNPDN/tree/709db464e7bfea64ada924a762819f3fbe968b97)
- **SuiteSparse, SciPy, KLayout, ngspice.** Used directly through the pinned Python dependencies, native libraries and CLI. A two-binary-variable SciPy MILP smoke test confirmed HiGHS returns the expected optimum. HiGHS provides bounded reference capability through SciPy. This initial solver has no matched MILP formulation, and sparse Dijkstra suffices for its fixed track graph. [SuiteSparse](https://github.com/DrTimothyAldenDavis/SuiteSparse) · [SciPy MILP](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) · [KLayout extraction](https://www.klayout.de/doc-qt5/code/class_LayoutToNetlist.html) · [ngspice](https://ngspice.sourceforge.io/docs.html)
