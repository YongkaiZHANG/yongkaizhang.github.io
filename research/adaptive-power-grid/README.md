# Automatic Power Grid Synthesis for Chip Integration

Goal: generate a verified top-level power delivery network for already placed IP blocks from explicit physical and electrical constraints. Prefer reuse of existing open-source algorithms and libraries to new infrastructure. Novelty is not an acceptance requirement.

## Current implementation

[Research 004C prototype](research004c/PROTOCOL.md) is the existing executable multi-IP synthetic validation baseline. Its M1/M2 fixture is not a realistic global routing target. The next implementation should accept eligible upper-metal resources as input rather than hardcode a layer or a particular floorplan.

From this directory, install the pinned Research 003 and Research 004 requirements in an isolated Python environment with SuiteSparse/CHOLMOD and ngspice. See the protocol for full prerequisites.

```sh
python -m pip install -r research003/requirements.txt -r research004/requirements.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest research004c.test_model
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research004c.benchmark --out /tmp/research004c --check
```

The current prototype is not yet a general input-driven generator. Preserve reusable sparse solving, IP models, rule checks and independent tests while adapting OpenROAD PDNGEN, OpeNPDN and PDNSim where appropriate. Require a machine-readable input/output contract, legal upper-metal routes and vias, complete workload verification, and explicit feasible, unresolved or certified-infeasible status.

## Retained regression code

Research 002–004B packages remain for reproducibility and reusable numerical and geometry routines. Research 004C depends on the earlier models, solver and catalog. Do not remove dependencies before migrating and validating them. The original source, figures, articles and numerical evidence (including Research 001 and the retired browser displays) are available at the [frozen Git baseline](https://github.com/YongkaiZHANG/yongkaizhang.github.io/tree/90a7408d072d7ce58ddb766b52751d1f2a182c98/research/adaptive-power-grid). The earlier scientific results are not changed by this cleanup.

See [Issue #7, algorithm-first and reuse-first direction](https://github.com/YongkaiZHANG/yongkaizhang.github.io/issues/7#issuecomment-7417060620).
