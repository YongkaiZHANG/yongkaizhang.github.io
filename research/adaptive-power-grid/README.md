# Adaptive Power Grid Synthesis

[Research 001](research-001.html) studies current redistribution, exact DC port reduction, and discrete sizing in a synthetic two-branch network. The original issue script requires NumPy. The website serves static HTML, SVG figures, and the saved results.

## Reproduce Research 001

Run from the repository root with Python 3.12.16 and NumPy 2.3.5. The published baseline was captured on macOS arm64.

```sh
python3 -m venv .venv-research
. .venv-research/bin/activate
python -m pip install numpy==2.3.5
python research/adaptive-power-grid/pdn_research_001.py > /tmp/research-001-rerun.json
RESEARCH_001_RESULTS=/tmp/research-001-rerun.json python -m unittest discover -s tests -p test_research_001.py
```

The test independently checks the recorded width choices, circuit results, and derivatives using exact rational arithmetic. It also checks the stated tolerances for the numerical residuals. Floating-point last digits can vary across environments.

To regenerate the three quantitative SVGs from the saved JSON, install Matplotlib and run the plot script. The two circuit schematics are authored SVGs.

```sh
python -m pip install matplotlib==3.10.8
python research/adaptive-power-grid/make_figures.py
```
