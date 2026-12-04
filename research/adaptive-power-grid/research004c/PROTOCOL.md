# Research 004C. Multi-IP technology-aware power-grid synthesis

This is the first executable multi-IP milestone based on [9a99e0b](https://github.com/YongkaiZHANG/yongkaizhang.github.io/commit/9a99e0b412cd2df466d09dcbc501a478cd17b90e) and [Issue #7](https://github.com/YongkaiZHANG/yongkaizhang.github.io/issues/7). All source records and geometries are synthetic. Research 001–004B evidence remains frozen.

## Reproduce

From `research/adaptive-power-grid`, install the pinned Research 003 and 004 Python requirements into an isolated Python 3.12 environment. Install SuiteSparse development headers and ngspice. Run:

```sh
python -m pip install -r research003/requirements.txt -r research004/requirements.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest research004c.test_model
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research004c.benchmark --out /tmp/research004c --check
```

The check compares results and uncompressed GDS archive members. The timing file captures one cold run per method/fixture under Python allocation tracing and remains a separate host observation. It records preprocessing, search, final GDS/solver/ngspice verification, total wall time, process RSS high-water mark, and per-method peak traced Python allocations. Native allocation per method is outside the traced measure. Shared historical replay and result serialization are separate from optimization timing. Compare distributions and matched budgets in a later scale study.

## Physical contract

- `fixture.py` retains actual IP shapes, halo and transformed terminal rectangles under the Research 003 exact 8.88 µm allocation grid. Four distinct rails represent a 1.0 V CORE and a 0.8 V I/O domain with independent returns. CORE uses two supply feeds and one return feed. The fixtures publish explicit signed IP port transfers as nonnegative current magnitudes from supply to return, complete correlated scenario columns, and individual differential voltage floors.
- The inherited synthetic technology profile is identified by its hash in the result. The 004C directional overlay uses M1 horizontally and M2 vertically, retaining the profile's width catalogs/caps, manufacturing grid and rule values. The overlay and two modeled per-cut electrical numbers are explicitly synthetic. FreePDK45's unknown foundry values remain unknown and its older horizontal rule subset is untouched.
- Mandatory trunks and orthogonal branches provide fixed port access. An optional parallel arm plus two legs can close a ring through actual individual cuts. Each proposal checks finite track/width choices, spacing and area, the die and routing masks, obstruction clearance, sliding M1 density across tile seams, arrangement-specific via enclosure, same-layer isolation, and a shared metal budget. Same-layer jogs, general polygons, multi-cut sharing, arbitrary routes and qualified rule decks are outside this first geometric family.
- GDS contains actual rectangles and physical via cuts, split ownership across tile seams, and a manifest for physical layer/rail names. Transformed load pins and source terminals are exported as nonconductive marker datatypes. Readback requires exact agreement with the original fixture for die bounds, all blockage rectangles, and every marker’s name, layer, net, and coordinate rectangle. Markers stay outside metal area and connectivity. Independent readback merges seam fragments in KLayout and measures width, area, spacing, blockage, enclosure and density on the emitted geometry. KLayout's netlist engine probes physical continuity across all electrical nodes without connecting distinct labels by fiat. A direct geometry extractor recovers strip/cut resistances from the readback and must match the candidate circuit before publication. Fresh SuperLU and ngspice independently verify all final workload columns. The final gate requires each workload exactly once, recomputes every IP differential and every branch’s absolute capacity utilization from the reference solutions, and rejects any feasibility disagreement. Viewer metrics use the reference assessment. Each node’s voltage color and deviation use its fixture nominal rail, including 0.8 V for I/O supply.

## Electrical model and adjoint

Orient each extracted edge arbitrarily. For incidence matrix B with free/fixed columns Bf and Bs, and G = diag(g), solve

```text
K = Bfᵀ G Bf
K vf = Jf − Bfᵀ G Bs vs
ie = ge (ve,a − ve,b),      gstrip = width / (sheet resistance × length)
Dk = v(IPk+) − v(IPk−)
```

Each scenario stamps equal-and-opposite current at the paired pins. Accept only if every Dk meets its IP floor and every absolute branch current is at or below its derated capacity. All observations are evaluated globally. Via resistance 0.8 Ω, nominal cut capacity 1.2 mA and the 5% derating are synthetic model choices. One-dimensional branch models exclude current crowding, contact spreading, package impedance and internal IP response.

For active IP contrast row c and fixed source voltages, solve Kᵀ λ = cf using the existing factor. The conductance derivative is −(Bf λ)e (B v)e. The second term uses the full voltage vector, including edges attached to fixed sources. For a width update on one strip, g is proportional to width and the derivative of its active margin is the sum of branch terms. This first method uses the active voltage constraint and a capacity-violation ranking term as a proposal heuristic. It does not differentiate the utilization maximum. Central differences exercise a source branch, return branch and via on the actual extracted network. Topology insertions receive discrete probes. Each legal proposal is fully re-solved before accepting it.

## Candidate generation and comparisons

| Method | Design-space policy |
| --- | --- |
| Uniform | Ganged legal widths on the mandatory routes, reporting the best acceptable baseline. Its restriction to mandatory uniform routes is intentional. |
| Current-driven | Width edits from incumbent utilization and discrete ring alternatives. |
| Discrete adjoint | Width edits ranked by predicted differential margin per width/length cost, with the same ring alternatives and acceptance as current-driven. |

The reusable cache is bounded by the probe cap in one fixture/method. Each method charges its own preflight. It builds the base layout directly and generates neighbors only when observed. A disconnected or empty design never gives a usable circuit. Fixed-topology edits can reuse the guarded CHOLMOD incumbent when graph, source and all injection columns match. A new pattern uses fresh analysis. Load-only ECO reuses an existing factor and compares with a cold geometry/extraction/SuperLU solve. No global collection of solved candidates is prepared. Candidate selection and acceptance remain distinct, and the final GDS output is independently verified.

With R active strips, X actual intersecting cuts, T terminals and W declared density-window breakpoints per axis, the present pairwise physical guard takes O(R² + X² + W²R) worst case, with sparse contact/edge storage O(R + X + T). A local neighbor list is O(R plus optional ring groups). Factorization and memory depend on graph ordering and fill; every solve recovers all branches. Benchmark cap is 26 evaluations or a 12 s search guard, with no claim of matched wall-budget advantage. Pairwise geometry and full restamping on topology changes are current scale limitations and candidates for spatial indexing.

## Findings and scope

The four-IP development fixture is feasible under all three methods. The two reinforcement methods each used 5.0363 µm² and 1.451 mV positive worst margin. The uniform baseline used 6.7347 µm² and 11.288 mV positive worst margin. The adjoint method used 7 forward solves and 6 adjoints. Current-driven used 15 forward solves. These probe counts do not measure closure speed. The seven-IP, larger held-out placement remained unresolved with all three methods at the declared stopping criteria. Its optimized layouts expose negative margin and attempted alternative rings. A signed CORE branch reverses across load cases in each floorplan. The area-limited fixture fails a mandatory metal-area lower bound. The via-limited fixture fails a single possible access-cut bound independently of resistance.

The Research 002 16×16 replay reproduced zero feasible uniform candidates out of nine. Best uniform witnessed external current capacity. The archived topology search instead witnessed an internal differential constraint. These distinct witnesses motivate catalog/resource and internal-contract diagnostics along with search changes. The historical case remains unresolved.

Next stages include placement and pin ECO timing, joint domain track competition in a larger routing catalog, shared-return and richer IP models, wider ECO and held-out populations, adaptive DCFO, constrained continuous legalization and a coupled HiGHS formulation. Conclusions about generalization, algorithm superiority, Totem rerun reductions and qualified signoff require separate evidence.

## Related work

| Source | Relevance to this pilot |
| --- | --- |
| Boyd, Vandenberghe, El Gamal and Yun, ISPD 2001 | Established joint robust rail width sizing under voltage and current constraints. Their optimization setting differs from our discrete legal route choices. [Author paper page](https://web.stanford.edu/~boyd/papers/rob_glob_pg.html) |
| Chhabria and Sapatnekar, OpeNPDN, IEEE TCAD, 2021 early access | Demonstrates regional template refinement around macros, sources and routing pressure. This pilot instead runs a fresh physical-electrical check on each probed edit. [Author manuscript](https://arxiv.org/abs/2110.14184) |
| OpenROAD PDN generator and PDNSim | Define an external workflow for orthogonal rings, straps, explicit sources, connectivity and IR analysis. An external comparison must align geometry, loads, rails and resistances. [PDNGEN](https://openroad.readthedocs.io/en/latest/main/openroad/pdn/README.html) · [PDNSim](https://openroad.readthedocs.io/en/latest/main/openroad/psm/README.html) |
