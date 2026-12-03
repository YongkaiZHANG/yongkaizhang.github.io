# Yongkai Zhang engineering portfolio

A static GitHub Pages site served from the root of `main`. HTML, CSS, ES modules, and downloadable synthetic examples require no application build or package installation.

## Validate changes

Run from the repository root:

```sh
python3 scripts/check_site.py
node --test tests/*.test.mjs
python3 -m http.server 8000
```

Open the website at `http://localhost:8000`. Exercise the light and dark themes, keyboard controls, all three public tool links, downloads, and the labs on desktop and a narrow viewport. Verify the resulting GitHub Pages deployment against the pushed commit.

The browser models use `experiments/models.mjs`, `experiments/fixtures.mjs`, and `experiments/hybrid.mjs`. Tests check deterministic outcomes and reference agreement. Benchmark times are local measurements and are not test thresholds.

Only public or synthetic inputs belong in the repository. Keep case-study examples free of employer data and confirm professional claims before updating the profile or CV.
