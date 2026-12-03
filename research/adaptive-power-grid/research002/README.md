# Research 002 reproduction package

Run from the `research/adaptive-power-grid` directory in the portfolio checkout or from the root of the extracted source archive. The archive is self-contained for scientific reproduction. Install Python 3.12 and ngspice. The recorded full run used Python 3.12.3, NumPy 2.3.5, SciPy 1.16.3, ngspice 46, and one OpenBLAS thread on macOS arm64. GitHub CI uses Python 3.12.16 and the Ubuntu 24.04 ngspice package. Matplotlib 3.10.8 is used for SVG output.

```sh
python3 -m venv .venv-research
. .venv-research/bin/activate
python -m pip install -r research002/requirements.txt
export OPENBLAS_NUM_THREADS=1
python -m unittest research002.test_research002
python -m research002.run --smoke --output /tmp/research002-smoke.json
python -m research002.run --output /tmp/research002-rerun.json
```

The smoke includes direct ngspice probes, flat/reduced comparison, independent LP support checks, bounded optimization and analytical checks. The full command adds the held-out placement seed, larger meshes, repeated timing, 12-port sensitivity, geometry snapshots, and exported coefficients. Reproduced timings and last floating-point digits vary by host. Compare constraint decisions, accepted discrete states on the same fixtures, and documented numerical tolerances. The JSON file retains per-run timing samples and SHA-256 input hashes. The 25 maps consist of one initial map and 24 independently changed single-catalog choices. Three repeat streams rotate timing order and report medians of aggregate elapsed time.

Regenerate offline plots from the saved evidence with `python -m research002.plot`. In the website checkout, run `python -m research002.summarize` to refresh the article tables and `python -m research002.bundle` to refresh the source archive. The package ships the published numerical run and reproducible figure source. The upstream [Matplotlib](../licenses/Matplotlib.txt) and [DejaVu](../licenses/DejaVu.txt) notices cover plot generation and the font outlines. The mesh diagrams and all numerical fixtures are independently authored and synthetic. No proprietary inputs or third-party benchmark files are bundled.

## Version 1 data contracts

- `fixtures.json` declares units, domain names and source voltages, layer rules, wire widths, via cut catalog, load-domain inequalities, IP port order and component proxies, seeds, excluded cells, and exact search budgets. Seeds initialize NumPy’s default PCG64 generator and determine placement and IP variation. The 12-port comparison deterministically reuses the 16×16 specification with six taps per rail.
- The result schema stores `environment`, `input_sha256`, `workload_vertices`, `cases`, `higher_port_count`, `exemplar`, `example_contract_package`, and `certificate_package`. A smoke run omits full scaling and publication snapshots. Each search result carries feasibility, termination, exact probe count, and accepted incumbent history. Minimum feasible uniform status describes nine catalog combinations. A bounded search without a feasible incumbent is unresolved, even if it lowered violation merit.
- The portable contract has `schema_version`, an IP fingerprint, port conductance `S` in siemens, affine port injection `eta` in amps, and voltage/current recovery matrices split into port and workload columns. The three workload columns are ordered constant, mode 1, mode 2. Port order is VDD left, VDD right, VSS left, VSS right in the default fixture. Only the optional reference descriptor contains internal resistors. To consume a previously exported model, use a trusted expected fingerprint, check coefficient dimensions with `Contract.from_export`, and pass a binding of port indices and model to `assemble_ports`. The top-only API requires no IP resistor list.
- The certificate embeds the declared six-coordinate box, inequalities and original safety rows in binary float representation, plus kept indices and certificates containing nonnegative weights and rational upper bounds. The source verifier recomputes the bound and requests a full-row decision for a candidate outside the declared domain. Version scopes are independent of HTML asset query hashes.
- Geometry records carry rail, layer, rectangle bounds in µm and cut bounds. The figure snapshots identify the workload vertex and contain ordered node/edge arrays for linking coordinate, branch orientation, voltage, and signed current. The available wire catalog is a centerline length resource. It excludes blocked cells and includes optional reserve corridors.

[Protocol](PROTOCOL.md) · [Derivation and numerical contract](METHOD.md) · [Literature evidence matrix](LITERATURE.md) · [Reference records](references.bib)
