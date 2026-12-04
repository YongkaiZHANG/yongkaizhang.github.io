# Browser evidence for Research 004A and 004B

The viewer displays positive-area rectangles read from each exported GDS cell by KLayout. The JSON maps every preview back to a named GDS file and its SHA-256. No visual geometry is hand-traced. Geometry, layer toggles and zoom use the same integer DBU coordinates. Electrical modes offset M2 markers for readability. Node and branch tables retain exact labels and report units and branch directions.

Research 004A uses its published ideal-terminal DC model and exact guardband enumeration. Source/load markers correspond to the model's ideal terminals. It does not assign voltage to interior nodes or electrically model its via probes. The guardband plot displays the fixed nominal layout and the table records feasible counts and reoptimized areas. Derived layouts for feasible guarded catalog choices can be selected in the viewer.

Research 004B re-materializes the reported algorithm options as GDS, rechecks declared geometry, extracts rail connectivity again and reruns the sparse solutions for all workload columns. A rational solve of the extracted resistor graph makes display values reproducible across solver platforms. Every node and branch value is compared against CHOLMOD and SuperLU, with the independent exact rail oracle checking delivered voltage and peak utilization. Its guardband plot varies current capacity while holding the selected design and applied currents fixed. The plot is a capacity sensitivity calculation, not an optimization history. Benchmark timings come from the original reports and exclude costs as documented in the viewer. Unmeasured metrics stay blank.

The stricter 004B acceptance rejects invalid or incomplete observation vectors and applies the published limits without using a favorable acceptance tolerance. Extraction verifies declared geometry, requires all four physical terminals, cross-checks both terminal and internal-node continuity with KLayout, and checks that declared conductor/via labels agree with extracted terminal components. See [Research 004B protocol](../research004b/PROTOCOL.md) for modeled constraints and scope.

Run from the adaptive-power-grid directory with the existing Research 003 and Research 004 dependencies:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_results --output /tmp/research-results --check
python -m unittest test_result_evidence
```
