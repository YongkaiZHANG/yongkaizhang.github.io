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

## Browser checks

The optional Chromium regression suite uses Playwright as a development tool. It does not affect the deployed site. Install it temporarily or make an existing Playwright installation available to Node:

```sh
npm install --prefix /tmp/portfolio-qa playwright
/tmp/portfolio-qa/node_modules/.bin/playwright install chromium
PLAYWRIGHT_MODULE=/tmp/portfolio-qa/node_modules/playwright node tests/browser.mjs http://localhost:8000
```

Set `CHROMIUM_EXECUTABLE` to test an installed Chromium-based browser. Set `AXE_SCRIPT` to an axe-core browser bundle to run the optional automated accessibility scan. The same runner accepts the public GitHub Pages URL for post-deployment checks.

The hybrid benchmark enumerates full candidate sets before timing. A same-origin worker handles five alternating trials and returns separate build, query, and total samples to the UI. The coincident case is bounded to 400 pads per die because it materializes every candidate. When a release changes an imported browser module contract, update the versioned URL at the corresponding entry point so a retained browser cache cannot pair old and new interfaces.
