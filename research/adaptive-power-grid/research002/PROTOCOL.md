# Research 002 experimental protocol

Test whether an independently compiled multiport DC contract preserves signed currents and hidden differential voltages in repeated top-level solves, and whether reusing it reduces work once assembly and recovery are included. A disagreement outside stated solver tolerances falsifies equivalence. A measured tie or slowdown defeats the throughput hypothesis for that configuration. Exact Schur reduction and sensitivity-based grid correction are established methods.

Use two shared affine workload coordinates with bounds `0 ≤ z₁,z₂ ≤ 1` and `z₁+z₂ ≤ 1.25`. Freeze this correlated domain, the material proxies, seeds, source coordinates, and discrete candidate catalog in the fixture. The nominal point is its declared interior point, not inferred from the held-out results. Each active topology and width choice fixes one conductance matrix.

| Stage | Evidence | Stop condition |
|---|---|---|
| Circuit sanity | Analytic rail voltage, port current sign, nullspace, and derivative. ngspice DC at several workloads. | Investigate any voltage or current discrepancy. |
| Contract equivalence | Flat and reduced solutions and all recovered observations on changing external maps. Count factorizations, nonzeros, compile cost and end-to-end timings. | A mismatch blocks performance claims. |
| Workload certificate | Affine observation support at exact polygon vertices and independent LP with witnesses. Verify both signed limits. | A missed violation blocks robust feasibility claims. |
| Search comparison | Uniform exhaustive width/cut sweep, current and hotspot ranking, adjoint ranking with a common bounded exact evaluator. Tiny exhaustive search checks a known domain. | Compare cost among feasible outputs only. |
| Geometry and transfer | Reconstruct the accepted edge/via graph from shapes. Evaluate disconnected, infeasible and return-path stress cases, held-out loads, and legal topology edits. | Record rejected, stalled, and capped runs explicitly. |

Correctness precedes timing. Use the same candidate sequence, symbolic ordering options and recovery observables in the solver comparison. Use the same exact feasibility evaluator and candidate-probe budget for the local search rankers. An iterative width policy serves as the fixed-topology optimization baseline. The tiny exhaustive run only certifies its own declared finite domain. Timing results characterize the measured host and workloads.
