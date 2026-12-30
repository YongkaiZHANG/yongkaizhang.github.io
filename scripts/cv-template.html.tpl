<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Yongkai Zhang — Curriculum Vitae</title>
  <meta name="author" content="Yongkai Zhang">
  <meta name="description" content="CV of Yongkai Zhang — Analog IC Layout Engineer.">
  <style>
/*__FONT_CSS__*/
@page { size: A4; margin: 0; }
:root {
  color-scheme: light;
  --ink: #10263a;
  --muted: #40586c;
  --subtle: #5d7385;
  --accent: #0d6678;
  --rule: #c9d7e2;
  --wash: #f0f6f9;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #fff; color: var(--ink); }
body { font-family: "Instrument Sans", system-ui, sans-serif; font-size: 9.2pt; line-height: 1.45; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
a { color: inherit; text-decoration: none; }
.page { display: flex; flex-direction: column; width: 210mm; min-height: 297mm; padding: 12mm 14mm 9mm; background: #fff; }
.header { display: grid; grid-template-columns: 1.45fr 1fr; align-items: end; gap: 8mm; padding-bottom: 4mm; border-bottom: 1.2pt solid var(--ink); }
h1 { margin: 0; font-size: 29pt; line-height: .95; letter-spacing: -.045em; font-weight: 700; }
.role { margin: 2mm 0 0; color: var(--accent); font-size: 11.6pt; font-weight: 630; letter-spacing: -.01em; }
.contact { color: var(--muted); font-size: 8.9pt; line-height: 1.7; text-align: right; }
.contact a { color: var(--accent); }
.contact .row + .row { margin-top: .15mm; }
.contact .links { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .3mm 2.4mm; }
.summary { max-width: 178mm; margin: 3.7mm 0 0; color: var(--muted); font-size: 9.55pt; line-height: 1.48; text-wrap: pretty; }
.body { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(0, .92fr); align-items: start; gap: 8mm; margin-top: 4.7mm; margin-bottom: 3.5mm; }
.sec { margin: 0 0 4mm; }
.sec:last-child { margin-bottom: 0; }
h2 { margin: 0 0 2mm; padding-bottom: 1mm; border-bottom: .55pt solid var(--rule); color: var(--ink); font-size: 10.6pt; font-weight: 700; letter-spacing: -.01em; line-height: 1.2; }
.job-title { margin: 0; font-size: 10.8pt; font-weight: 680; letter-spacing: -.012em; line-height: 1.25; }
.job-meta { display: flex; flex-wrap: wrap; gap: .3mm 1.6mm; margin: .9mm 0 2.2mm; color: var(--subtle); font-size: 8.8pt; line-height: 1.4; }
.job-meta strong { color: var(--ink); font-weight: 640; }
.job-meta span + span::before { content: "·"; margin-right: 1.6mm; color: var(--rule); }
.win { margin: 0 0 2.2mm; padding: 2.1mm 3mm; border-radius: 2.2mm; background: var(--wash); color: var(--muted); font-size: 8.9pt; line-height: 1.45; }
.win strong { color: var(--ink); font-weight: 690; }
ul.bullets { display: grid; gap: 1.1mm; margin: 0; padding-left: 4.2mm; }
ul.bullets li { padding-left: .4mm; color: var(--muted); line-height: 1.45; }
ul.bullets li::marker { color: var(--accent); }
.project + .project { margin-top: 2.6mm; padding-top: 2.5mm; border-top: .5pt solid var(--rule); }
.project h3 { margin: 0 0 .7mm; font-size: 9.7pt; font-weight: 680; line-height: 1.3; }
.project h3 a { color: var(--accent); }
.project p { margin: 0; color: var(--muted); font-size: 8.8pt; line-height: 1.45; }
.project p a { color: var(--accent); }
.edu + .edu { margin-top: 2.7mm; }
.edu h3 { margin: 0 0 .5mm; font-size: 9.7pt; font-weight: 680; line-height: 1.3; }
.edu p { margin: 0; color: var(--muted); font-size: 8.9pt; line-height: 1.4; }
.edu .date { display: block; margin-top: .35mm; color: var(--subtle); font-size: 8.4pt; font-variant-numeric: tabular-nums; }
.rail { padding: 4mm 4.2mm 3.4mm; border: .6pt solid var(--rule); border-radius: 3mm; background: var(--wash); }
.rail h2 { margin: 0 0 2.5mm; padding-bottom: 0; border: 0; font-size: 10.6pt; }
.skills { display: grid; gap: 2.2mm; margin: 0; }
.skills dt { margin: 0 0 .35mm; color: var(--ink); font-size: 8.5pt; font-weight: 680; line-height: 1.3; }
.skills dd { margin: 0; color: var(--muted); font-size: 8.55pt; line-height: 1.42; }
.skills dd a { color: var(--accent); }
.rail .extra { margin-top: 2.9mm; padding-top: 2.5mm; border-top: .5pt solid var(--rule); }
.rail .extra h3 { margin: 0 0 .5mm; font-size: 8.5pt; font-weight: 680; line-height: 1.3; }
.rail .extra p { margin: 0; color: var(--muted); font-size: 8.55pt; line-height: 1.42; }
.rail .extra a { color: var(--accent); }
.footer { display: flex; justify-content: space-between; gap: 4mm; margin-top: auto; padding-top: 2mm; border-top: .55pt solid var(--rule); color: var(--subtle); font-size: 7.9pt; }
.footer a { color: var(--accent); }
</style>
</head>
<body>
  <main class="page">
    <header class="header">
      <div>
        <h1>Yongkai Zhang</h1>
        <p class="role">Analog IC Layout Engineer</p>
      </div>
      <div class="contact">
        <div class="row">Mechelen, Belgium</div>
        <div class="row"><a href="mailto:yongkaizhang3@gmail.com">yongkaizhang3@gmail.com</a></div>
        <div class="row links"><a href="https://yongkaizhang.github.io">yongkaizhang.github.io</a><a href="https://be.linkedin.com/in/yongkai-zhang-429627239">LinkedIn</a><a href="https://github.com/YongkaiZHANG">GitHub</a></div>
      </div>
    </header>

    <p class="summary">Analog IC Layout Engineer with experience in ASIC and pixel top-level layout for CMOS image sensor products, including hybrid bonding definition, padring layout, and top-level tape-out signoff support. Hands-on experience with Cadence Virtuoso, Calibre, and Argus for DRC, LVS, stacked LVS, LVL, antenna debugging, and issue closure. Strong in layout methodology improvement through SKILL and Python scripting.</p>

    <div class="body">
      <div class="main-column">
        <section class="sec">
          <h2>Professional experience</h2>
          <h3 class="job-title">Junior Analog Layout Design Engineer</h3>
          <p class="job-meta"><strong>OmniVision</strong><span>Mechelen, Belgium</span><span>Sep 2023 – Dec 2026</span></p>
          <p class="win">Contributed to <strong>3 successful tape-outs</strong> across 40&nbsp;nm and 65&nbsp;nm process technologies, and supported <strong>1 ECO project</strong>.</p>
          <ul class="bullets">
            <li>Contribute to ASIC and pixel top-level layout design for CMOS image sensor products.</li>
            <li>Define and implement hybrid bonding structures and padring layout as part of top-level integration.</li>
            <li>Perform top-level physical verification and signoff support for tape-out, including LVS, DRC, stacked LVS, LVL, antenna debugging, checklist execution, and issue closure.</li>
            <li>Develop SKILL and Python scripts to improve layout methodology and automate repetitive tasks, including label handling workflows.</li>
            <li>Collaborate with design and layout teams to resolve top-level integration and verification issues, and support junior engineers in layout debugging.</li>
          </ul>
        </section>

        <section class="sec">
          <h2>Selected independent projects</h2>
          <div class="project">
            <h3><a href="https://yongkaizhang.github.io/research/adaptive-power-grid/#feed-study">SKY130 power delivery</a></h3>
            <p>Matched 8,438 via cuts in the Tiny Tapeout 3 GDSII layout to the routed DEF. Cross-checked 672 tap voltages with ngspice across three normalized load cases.</p>
          </div>
          <div class="project">
            <h3><a href="https://yongkaizhang.github.io/articles/hybrid-bond-scale.html">Hybrid-bond verification</a></h3>
            <p>Reduced distance checks from 160,000 to 400 using spatial hashing on a regular synthetic grid of 400 pads per die. Both methods found the same 366 pairs.</p>
          </div>
          <div class="project">
            <h3>Layout automation tools</h3>
            <p>Built the <a href="https://yongkaizhang.github.io/projects/pixel-array.html">Pixel Array Generator</a>, <a href="https://yongkaizhang.github.io/projects/floorplanner.html">IC Floorplanner</a> with Virtuoso SKILL export and a browser-based <a href="https://yongkaizhang.github.io/projects/skill-editor.html">SKILL Editor</a>.</p>
          </div>
        </section>

        <section class="sec">
          <h2>Education</h2>
          <div class="edu">
            <h3>KU Leuven</h3>
            <p>Master’s in Electronics and ICT Engineering Technology · Belgium</p>
            <span class="date">Sep 2021 – Sep 2023</span>
          </div>
          <div class="edu">
            <h3>Chongqing University of Posts and Telecommunications</h3>
            <p>Bachelor’s in Microelectronics Science and Engineering · China</p>
            <span class="date">Sep 2017 – Jul 2021</span>
          </div>
        </section>
      </div>

      <aside class="rail">
        <h2>Technical toolkit</h2>
        <dl class="skills">
          <div><dt>IC layout &amp; integration</dt><dd>ASIC and pixel top-level layout for CMOS image sensors (CIS), hybrid bonding, pad ring layout, floorplanning and tape-out signoff support.</dd></div>
          <div><dt>Physical verification</dt><dd>Design rule checking (DRC), layout versus schematic (LVS), stacked LVS, layout versus layout (LVL), antenna debugging and issue closure.</dd></div>
          <div><dt>EDA tools &amp; scripting</dt><dd>Cadence Virtuoso, Calibre, Argus and Linux. SKILL, Python, C and JavaScript.</dd></div>
          <div><dt>Power integrity</dt><dd>DC IR drop and branch current analysis, GDSII and DEF geometry checks with KLayout, circuit validation with ngspice.</dd></div>
          <div><dt>EDA algorithms</dt><dd>Spatial hashing for pad matching, incremental spacing checks, netlist graph matching by backtracking and A* routing with bend penalties.</dd></div>
        </dl>
        <div class="extra">
          <h3>Languages</h3>
          <p>Chinese (native) · English (fluent)</p>
        </div>
        <div class="extra">
          <h3>Research interests</h3>
          <p>AI-assisted physical design, 3D IC integration, hybrid bonding and analog layout automation.</p>
        </div>
      </aside>
    </div>

    <footer class="footer">
      <span>Yongkai Zhang · Analog IC Layout Engineer</span>
      <span><a href="https://yongkaizhang.github.io/about.html">yongkaizhang.github.io/about.html</a></span>
    </footer>
  </main>
</body>
</html>
