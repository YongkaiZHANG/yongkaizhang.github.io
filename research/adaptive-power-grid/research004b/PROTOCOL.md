# Research 004B — From tiled geometry to a sparse circuit

## Reproduction

Use Python 3.12, SuiteSparse with CHOLMOD development headers, and ngspice. The package reuses the pinned Research 003 and Research 004A Python requirements. Run from `research/adaptive-power-grid` or from the extracted source bundle root:

```sh
python -m pip install -r research003/requirements.txt -r research004/requirements.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest research004b.test_model research004b.test_compare
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research004b.benchmark --output /tmp/research004b --check
```

Omit `--check` when running the standalone bundle, which cannot contain its own source archive. The check compares the numerical JSON and uncompressed archive members. Timings are a separately recorded single cold setup and search trace. KLayout, SciPy and the complete synthetic profile hash are recorded in the results. Earlier study artifacts and technology rules are unchanged.

## Physical layout and provenance

- Two 8.88 µm tiles, expressed as 3,552 integer DBU at 2.5 nm/DBU. The existing Research 003 allocator holds a single synthetic load IP fixed in the right tile and resolves its actual translated pin rectangles. The route generator preserves seam ownership and checks seam signatures.
- The technology profile is the explicit-cap synthetic fixture from 004A. Each rail uses one continuous M1 strap at 8, 12, or 16 DBU, with an optional 12 or 28 DBU M2 route. The M2 route connects through two actual V1 cuts at physical overlaps. Each option shares the same horizontal track lattice, candidate rule checks, fixed pin geometry and tile constraints. Two independent rails yield 81 candidate layouts.
- A separate mandatory-transfer fixture splits M1 between the cuts, requiring M2 for connectivity. Dropping one V1 cut leaves the remaining geometry legal under the declared subset and opens the supply rail. The standard GDS export includes metal and via geometry with a manifest. The fixture records transformed terminal rectangles separately.
- Via resistance of 0.8 Ω per modeled cut and current proxy of 1.2 mA per cut are explicit synthetic electrical parameters. They do not fill unknown foundry profile fields. Sheet resistance and metal current proxies retain their existing Research 004A synthetic provenance. The operational comparison derates each current proxy by 5%.

## Three independent checks

1. **Declared geometry:** Research 004A checks legal width, layer, manufacturing grid, rectangular unions, clearance, enclosure, cut size and array configuration, with an independent KLayout readback. The model accepts only a restricted horizontal rectangle family.
2. **Physical continuity:** the resistive extractor merges contiguous metal shapes within each physical layer, coalescing seam fragments. It discovers terminals and cuts through contained centered contact rectangles. Via edges exist only where the physical cut lands on both layers. The resistive graph must agree with the KLayout `LayoutToNetlist` terminal partition using physical regions, without using net labels to wire anything. This limited geometry-to-net comparison can detect an open even when the shape checks pass. It is not a full LVS implementation.
3. **Electrical model:** contact centers divide uniform strips into 1-D resistors with `R = R_sheet L / W`. Within a contact cross-section, voltage is modeled as uniform. Via edges have their explicitly parameterized resistance and capacity. Source contacts are fixed at 1 V and 0 V, and the transformed load pins receive balanced current injections. The Research 003 sparse graph solves KCL and recovers signed edge currents. Exact independent series/parallel formulas check every extracted option's unit response, and separate ngspice decks verify the published layouts. A four-design width-ECO trace compares guarded CHOLMOD reuse with fresh SuperLU, requiring identical extracted node IDs and branch orientation before reuse. Physical topology changes trigger a separate fresh model.

This model excludes junction/crowding resistance, current density fields, process-calibrated via behavior, dynamic loading, distributed IP sources, and unrelated same-layer geometries. Physical contact is extracted within the declared GDS subset; terminal voltages and branch laws remain modeling assumptions.

## Pilot comparison

All methods use the same materialized catalog, current scenarios, voltage and branch-current verifier, layer geometry, 5% proxy derating and union-area objective. They use the Research 003 fresh CHOLMOD backend per electrical probe in the matched experiment. The common extraction cost is recorded separately. Search probe ceiling is 32 for the heuristics. The exhaustive oracle checks all 81 physical candidates. The one-hot MILP reports its post-solve electrical verification probes separately from internal HiGHS work. Its model has a 10 s guard. Timings are single-host observations and should not be used to claim a speedup.

- **Uniform:** advances through symmetric choices in area order.
- **Projected adjoint:** for a 1 A test load, the fixed-topology resistance derivative is `dR/dg_e = -(V_u − V_v)^2`. Combine it with `dg/dw = g/w` to rank width edits by predicted resistance improvement per added metal. Width and topology moves use entries from the discrete physical catalog. A switch between absent and present M2 is evaluated separately with the reference solver.
- **DCFO:** diagnose source/load min cuts exactly by enumerating the very small extracted rail. The largest over legal options gives an optimistic rail capacity bound. Signed flow and voltage coefficients prioritize legal single-rail edits, followed by a fresh full electrical check. Compare direct demand with adaptive continuation, accepting only checked stages and requiring all full-demand scenarios before returning a feasible result. Direct and continuation use the same starting geometry, probe limit and pruning pass.
- **HiGHS MILP:** the fixture has one current load per rail and no shared geometry across rails. Select one already legal physical option on each rail. For every current scenario, constrain the sum of the two resistance-weighted voltage drops and each rail's precomputed maximum branch utilization. These are linear in the one-hot variables because the per-option coefficients come from each extracted, independent rail. The objective adds metal union areas. The selected candidate is re-solved before publication. This pilot is an exact option-selection MILP within the separable catalog. A coupled multi-IP network would require a nodal mixed-integer formulation.
- **Exhaustive:** independently verifies all 81 paired designs and checks the HiGHS optimum or infeasibility status.

The exact catalogue can certify fixture-specific infeasibility. A locally unsuccessful heuristic remains unresolved. Current continuation is a parameter sweep on a DC circuit, and passing one cut condition supplies no voltage guarantee. Optimizers for coupled tiles, vertical routing, multi-domain resource sharing, finer physical extraction, equal wall-time ablations and qualified electrical checks remain subsequent research.

## Sources

- [Research 004A rule provenance and scope](../research004/PROTOCOL.md)
- [KLayout physical connectivity API](https://www.klayout.de/doc-qt5/code/class_LayoutToNetlist.html)
- [SciPy 1.16.3 HiGHS MILP interface](https://docs.scipy.org/doc/scipy-1.16.3/reference/generated/scipy.optimize.milp.html)
