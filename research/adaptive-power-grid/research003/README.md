# Research 003 reproduction

This package is offline. Run from `research/adaptive-power-grid` with the unchanged adjacent `research002` directory. Python dependencies are pinned in `requirements.txt`. A native CHOLMOD library, working C compiler and ngspice are required. The installed wrapper raises an import/build failure if CHOLMOD is missing. All CHOLMOD fallbacks in the experiments remain in CHOLMOD and are reported by reason.

## Local environment and commands

The recorded macOS arm64 run uses SuiteSparse 7.7.0 / CHOLMOD 5.2.1, scikit-sparse 0.4.16, Python 3.12.3, NumPy 2.3.5, SciPy 1.16.3, ngspice 46, and Matplotlib 3.10.8. The result records linked libraries, BLAS/thread settings, OS, CPU and input hashes. On macOS, the native Homebrew installation was already present. The default Xcode selection was license-gated. Building with the Command Line Tools compiler alone failed to find standard headers. Selecting the Command Line Tools SDK explicitly resolved the build without changing the system Xcode selection.

```sh
python3.12 -m venv .venv-research003
. .venv-research003/bin/activate
# macOS build against the recorded native installation
export DEVELOPER_DIR=/Library/Developer/CommandLineTools
export SDKROOT="$(xcrun --show-sdk-path)"
export CC=/Library/Developer/CommandLineTools/usr/bin/clang
export CFLAGS="-isysroot $SDKROOT"
export LDFLAGS="-isysroot $SDKROOT"
export CHOLMOD_INCLUDE_DIR=/opt/homebrew/opt/suite-sparse/include/suitesparse
export CHOLMOD_LIBRARY_DIR=/opt/homebrew/opt/suite-sparse/lib
export PKG_CONFIG_PATH="$CHOLMOD_LIBRARY_DIR/pkgconfig"
python -m pip install -r research003/requirements.txt
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python -m unittest research003.test_gate_a
python -m research003.benchmark --smoke --output /tmp/research003-smoke.json
python -m research003.benchmark --output /tmp/research003-rerun.json
python -m research003.plot
```

Ubuntu 24.04 CI installs the distro `libsuitesparse-dev` and `ngspice` packages and records versions in the job and smoke artifact. The full benchmark timing is model and host specific. The plot command consumes the frozen `results.json` in this directory. Its hashes and the downloadable source archive refer to the measured revision `ac5180cb42e82f0938318985bbb0b0d7cc7cbe34`. Use the current checkout to reproduce the additional pre-merge safeguards. The archived timings exclude those additional checks.

## Models and versioned inputs

- `fixtures.json` defines version 1 of the synthetic tile manifest. Geometry is integer DBU, with exact decimal DBU/pitch and an explicit manufacturing step. IP master boxes and pins stay in master coordinates and are transformed by an explicit orientation and integer offset. Allocation, hard box, halo and per-layer blockages remain distinct. Net names are explicit IDs. Global supply aliases are not inferred.
- Templates in this milestone carry four side signatures. A cross-section is identified by its absolute transverse coordinate, layer, net and width. A seam is checked from both sides. Partial edge tile area is clipped to the die. The checker verifies declared interface compatibility. Full physical DRC and polygon extraction are outside its scope.
- The affine graph consumes ordered endpoints, source traces and signed injection columns. The versioned Research 002 workload and R002 material catalog translate to the same graph for all backends. Rank modifications use stamps in the original order; the solver owns its permutation. No ports, loads, or sources are reinterpreted when switching solvers.
- The result records inputs, allocation bounds and transformed pins, per-probe oracle deltas, fallback reasons, partition statistics, search outcomes and certificate performance. Times are in seconds, residuals are scaled by maximum component-wise absolute equation terms, and conductance, voltage and current use S, V and A. Raw traces contain candidate catalog indices. The voltage guardband is applied to the declared synthetic floor.

## Licenses and scope

No binary solver, PDK, proprietary design, or employer information ships with the study. The scikit-sparse wrapper is [BSD-licensed](https://github.com/scikit-sparse/scikit-sparse/blob/v0.4.16/LICENSE.txt). SuiteSparse packages have separate terms. The [CHOLMOD 7.7.0 distribution](https://github.com/DrTimothyAldenDavis/SuiteSparse/tree/v7.7.0/CHOLMOD) includes GPL-licensed Modify code and separately licensed components. This package calls the system library and requires users to install it separately. NumPy, SciPy and threadpoolctl use BSD-family licenses. Plot notices are under [Matplotlib](../licenses/Matplotlib.txt) and [DejaVu](../licenses/DejaVu.txt).

[Research protocol and sources](PROTOCOL.md) · [Research 002 reproduction](../research002/README.md)
