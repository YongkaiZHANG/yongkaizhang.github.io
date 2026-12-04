# Automatic Power Grid Synthesis for Chip Integration

Goal: generate a verified top-level power delivery network for already placed IP blocks from explicit physical and electrical constraints. Prefer reuse of existing open-source algorithms and libraries to new infrastructure. Novelty is not an acceptance requirement.

## Current implementation

[The chip-integration generator](research004c/PROTOCOL.md) takes already placed IPs, named rails, port geometry, workload currents and a configurable routing stack. It emits verified physical and electrical results or explicit diagnostics. Example configurations use synthetic upper metals M9 and M10 and run without source edits.

From this directory, install the pinned Research 003 and Research 004 requirements in an isolated Python environment with SuiteSparse/CHOLMOD and ngspice. See the protocol for full prerequisites and the output contract.

```sh
python -m pip install -r research003/requirements.txt -r research004/requirements.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m unittest research004c.test_integration
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research004c.benchmark_integration --out /tmp/chip-pdn --check
```

## Retained regression code

Research 002–004B packages remain for reproducibility and reusable numerical and geometry routines. Research 004C depends on the earlier models, solver and catalog. Do not remove dependencies before migrating and validating them. The original source, figures, articles and numerical evidence (including Research 001 and the retired browser displays) are available at the [frozen Git baseline](https://github.com/YongkaiZHANG/yongkaizhang.github.io/tree/90a7408d072d7ce58ddb766b52751d1f2a182c98/research/adaptive-power-grid). The earlier scientific results are not changed by this cleanup.

See [Issue #7, algorithm-first and reuse-first direction](https://github.com/YongkaiZHANG/yongkaizhang.github.io/issues/7#issuecomment-7417060620).
