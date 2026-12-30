# Yongkai Zhang engineering portfolio

A static GitHub Pages site served from the root of `main`. HTML, CSS, ES modules, and downloadable synthetic examples require no application build or package installation.

## Validate changes

Run from the repository root:

```sh
python3 scripts/check_site.py
python3 scripts/version_assets.py --check
python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.mjs
python3 -m http.server 8000
```

Open the website at `http://localhost:8000`. Exercise the light and dark themes, keyboard controls, all three public tool links, downloads, and the labs on desktop and a narrow viewport. Verify the resulting GitHub Pages deployment against the pushed commit.

The browser models use `experiments/models.mjs`, `experiments/fixtures.mjs`, and `experiments/hybrid.mjs`. Tests check deterministic outcomes and reference agreement. Benchmark times are local measurements and are not test thresholds.

Only public or synthetic inputs belong in the repository. Keep case-study examples free of employer data and confirm professional claims before updating the profile or CV.

## Public CV

The About / CV page (`about.html`) and the downloadable `cv.pdf` use the same professional content: experience, toolkit, education, languages and selected independent projects. The page publishes the email address but not the phone number.

`cv.pdf` is generated from `scripts/cv-template.html.tpl` so the browser page and PDF stay in sync. After `npm ci`, run:

```sh
node scripts/build_cv.mjs
```

The script writes `cv.pdf` and refreshes the `cv.pdf?v=` hash in `about.html`. Edit the template, not the generated PDF.

## Browser checks

The test-only dependencies come from `package-lock.json`. GitHub Actions preserves the static checks and model tests and then runs Playwright and axe against a local static server. Failed browser runs retain the server log and any captured screenshot, trace, and error log.

```sh
npm ci
npx --no-install playwright install chromium
AXE_SCRIPT=node_modules/axe-core/axe.min.js BROWSER_ARTIFACT_DIR=test-artifacts node tests/browser.mjs http://localhost:8000
```

Set `CHROMIUM_EXECUTABLE` to use an installed Chromium-based browser. Run the same suite against the deployed URL for a post-deployment check. Local-server CI and verification of the deployed Pages commit are separate checks.

## Asset URLs

After changing a browser entry point, module, worker, stylesheet, or referenced stylesheet asset, run `python3 scripts/version_assets.py` and commit the regenerated URL hashes. The generator follows the site's static dependency graph, so a change to an imported worker dependency changes the worker and entry URL as well. CI rejects stale hashes with `python3 scripts/version_assets.py --check`. The site remains static and Pages serves the committed files directly. Hash query strings give updated pages distinct cache keys and propagate dependency changes, but the URLs still point to mutable filenames. Previously issued URLs may eventually return the latest file after cache revalidation. They do not provide immutable historical asset snapshots.

## Educational model inputs

| Interface | Supported inputs and results |
| --- | --- |
| `allPairs`, `spatialBuckets` | Dense arrays of finite signed pad centers and a finite nonnegative tolerance in µm. Coordinates and tolerance are bounded by `Number.MAX_SAFE_INTEGER / 4` so cell indices remain safe. Empty arrays and duplicate coordinates are valid. Results preserve every qualifying pair, with an inclusive distance boundary. |
| `cornerTiles` | Rectangular binary raster using booleans or 0/1. Returns reconstructed tile ownership and corner neighbors. |
| `spacingViolations`, `updateSpacing` | Unique nonempty string IDs, finite axis-aligned bounds with positive area, and a finite nonnegative minimum spacing. Provide a prior state returned by the same model for incremental checking. A threshold change forces a full scan. |
| `matchNetlists` | Named ports and ordered named terminals on typed devices. Structurally invalid inputs throw. Well-formed unequal graphs return false. |
| `routeGrid` | Positive integer grid dimensions, integer coordinate pairs, in-bounds obstacles, and nonnegative finite bend cost and clearance. Blocked, out-of-bounds, or unreachable endpoints produce an empty route. |
| `compareCentroids` | Rectangular strings with both A and B groups, finite linear/quadratic coefficients, and optional aligned positive finite device weights. Omitted weights default to one. |
| `solvePowerNetwork` | Small educational DC networks with 0-indexed distinct edge endpoints, positive finite resistances, finite supply voltage, and one finite signed current per node. Node zero is the fixed supply. Positive other loads draw current. Singular or numerically unusable solves return null. |

The hybrid benchmark verifies full match sets before timing. A same-origin worker handles five alternating trials and times index build and query separately. The coincident case remains limited to 400 pads per die because matching-pair output can be quadratic. A run can be cancelled and times out after 20 seconds.


## Experiment export versions

`schemaVersion` describes the JSON structure. Version 1 adds explicit metadata while retaining the existing top-level fields, so readers can treat older exports without this field as the same layout. `modelVersion` describes experiment behavior. Increment it when a change can alter results or the meaning of measured outcomes. The hybrid benchmark retains its legacy `version` field as an alias for `modelVersion`. Its version 3 records the Phase 4 coordinate contract and exact/tiny-distance handling. The incremental DRC model is version 3 to identify its Phase 4 distance calculation and input contract. Asset URL hashes identify browser file revisions and are independent of both JSON versions.

The distance model uses IEEE-754 numbers within the documented coordinate limits. Exact-tolerance checks refer to represented coordinates, not arbitrary-precision decimal geometry. The benchmark remains bounded to the documented synthetic fixtures.
