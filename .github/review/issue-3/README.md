# Issue #3 visual review

The baseline is `8b9ad9c310f4078237de2ed3f562be54c77138cc`, the merge of PR #2. The after captures show `7fb5eb892986a2496458e407849f03b7dd3c3298`. A subsequent accessibility patch adds keyboard focus and names to scrollable code blocks. The captures and load observations are from the pictured revision. This review folder is outside the public site.

## Rendered comparisons

These contact sheets show Chrome screenshots of Home, Research & Lab, Notes, the power-grid series, Research 001, and the Hybrid Bond case study. Each sheet shows before and after in light and dark. The separate figure sheet shows the actual study circuit and plots at a more readable scale. The full-size capture set contains 120 PNGs, including plot and circuit crops.

- [Desktop 1440 px](1440.webp)
- [Tablet 768 px](768.webp)
- [Mobile 390 px](390.webp)
- [Narrow mobile 320 px](320.webp)
- [Research 001 figure details](figures.webp)

## Content and load observations

The figures put the circuit and numerical result ahead of derivations. The Home page uses thumbnails to preview project geometry or evidence flow. Notes uses native disclosures with all ten note bodies still in the page markup. The Research & Lab page distinguishes the research series from the educational labs and the notes. Its total includes explanations that stay with the two live demos.

| Page | Initially visible words before → after | Initial local response bodies, KiB before → after | Load event, ms before → after |
|---|---:|---:|---:|
| Home | 438 → 296 | 52.0 → 74.5 | 45.2 → 94.0 |
| Research & Lab | 500 → 467 | 61.4 → 68.5 | 59.7 → 83.0 |
| Notes | 792 → 178 | 49.9 → 55.8 | 36.7 → 34.2 |
| Research series | 127 → 131 | 46.1 → 54.7 | 32.9 → 50.9 |
| Research 001 | 1,618 → 1,711 | 140.5 → 154.1 | 124.0 → 112.5 |
| Hybrid Bond case study | 392 → 276 | 46.2 → 65.7 | 45.1 → 49.7 |

Word counts use whitespace-separated tokens from Chromium’s rendered `main.innerText` with disclosures closed. Asset and timing numbers are medians from five alternating cold-context loads per revision in Playwright 1.65.2 at 1440 px, light theme, on local uncompressed Python static servers. The byte counts include assets requested by the initial load and can include in-view lazy-loaded images. These samples describe the local test and do not estimate public load times. Home has the largest measured payload increase at 22.5 KiB, which includes the circuit, project thumbnails, and shared editorial CSS. Initial load times varied between runs. The site adds no global script.

## Figure sources and dependencies

The Matplotlib 3.10.8 generator reads the existing Research 001 JSON and produces the three result SVGs offline. Hatching and text mark designs that fail either model in the area comparison. The plots preserve axes, units, and thresholds. Native MathML supplies browser-rendered fractions and subscripts with no added JavaScript or fonts. The new project figures are standard-library-generated SVGs and depict synthetic examples. Reproduction commands and the Matplotlib and DejaVu notices are in the [research README](../../../research/adaptive-power-grid/README.md).

## Validation

Local static validation covered 17 pages and the recursive versioned asset graph. Five Python tests, 19 Node tests, and JavaScript syntax checks passed after `npm ci`. The pinned Playwright Chromium suite passed at 320, 390, 768, and 1440 px in both themes. Axe passed on nine desktop and eight mobile pages in both themes. Checks include note fragments, MathML layout, figure metadata against saved data, SVG resource safety, downloads, JSON exports, worker lifecycle, and existing tools and labs. Public Pages deployment of these changes requires the review merge.
