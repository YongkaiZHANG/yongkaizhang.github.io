const palette = ['#a74327','#14657b','#6f437b','#746017','#22694f'];
const inks = { cool: '#145a79', warm: '#a13a25', dark: '#243c42', seam: '#616c64' };
const NS = 'http://www.w3.org/2000/svg';
const fmt = (n, digits = 3) => n == null ? '—' : Number(n).toFixed(digits);
const words = text => text.replace(/(^|[-_])([a-z])/g, (_, join, char) => (join ? ' ' : '') + char.toUpperCase());
const labels = { feasible: 'Feasible', infeasible: 'Infeasible', 'proven-infeasible': 'Proven infeasible', 'search-exhausted': 'Search exhausted' };

function el(tag, value) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = value;
  return item;
}

function svg(tag, attrs, value) {
  const item = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) item.setAttribute(k, v);
  if (value !== undefined) item.textContent = value;
  return item;
}

function title(item, text) {
  item.append(svg('title', {}, text));
  return item;
}

function setOptions(select, entries, preferred) {
  select.replaceChildren(...entries.map(([value, name]) => {
    const option = el('option', name);
    option.value = value;
    return option;
  }));
  if (entries.some(([value]) => value === preferred)) select.value = preferred;
}

function table(caption, headings, rows) {
  const wrapper = el('div');
  wrapper.className = 'results-table-region result-data-table';
  wrapper.tabIndex = 0;
  wrapper.setAttribute('role', 'region');
  wrapper.setAttribute('aria-label', caption);
  const grid = el('table');
  grid.className = 'results-table';
  grid.append(el('caption', caption));
  const head = el('thead');
  const top = el('tr');
  for (const titleText of headings) {
    const th = el('th', titleText);
    th.scope = 'col';
    top.append(th);
  }
  head.append(top);
  const body = el('tbody');
  for (const [name, ...values] of rows) {
    const row = el('tr');
    const th = el('th', name);
    th.scope = 'row';
    row.append(th, ...values.map(value => el('td', value)));
    body.append(row);
  }
  grid.append(head, body);
  wrapper.append(grid);
  return wrapper;
}

function fullBox(layouts) {
  const boxes = layouts.flatMap(layout => [...layout.rectangles.map(r => r.box), ...(layout.show_die ? [layout.boundary] : [])]);
  if (!boxes.length) return [0, 0, 1, 1];
  return [Math.min(...boxes.map(b => b[0])), Math.min(...boxes.map(b => b[1])),
    Math.max(...boxes.map(b => b[2])), Math.max(...boxes.map(b => b[3]))];
}

function voltageColor(voltage, nominal, scale) {
  const high = nominal > 0;
  const fraction = Math.min(1, Math.abs(voltage - nominal) / scale);
  const a = high ? [244, 176, 142] : [151, 212, 228];
  const b = high ? [125, 31, 24] : [13, 69, 104];
  return `rgb(${a.map((value,i)=>Math.round(value+(b[i]-value)*fraction)).join(',')})`;
}

function plan(layout, observation, settings, box, name) {
  const { zoom, focus, vertical, mode, visible, layerColors } = settings;
  const [x0, y0, x1, y1] = box;
  const w = Math.max(1, x1 - x0);
  const h = Math.max(w / 2.2, y1 - y0);
  const width = w * 1.09 / zoom;
  const height = h * 1.15 / zoom;
  const left = (x0 + x1 - width) / 2 + w * (focus - .5) * (1 - 1 / zoom);
  const top = -(y0 + y1 + height) / 2 - h * (vertical - .5) * (1 - 1 / zoom);
  const image = svg('svg', { viewBox: [left, top, width, height].join(' '), role: 'img',
    'aria-label': `${name} GDS layout, ${mode} view` });
  const point = node => [node.x, -node.y + (mode !== 'layout' && layerColors.get(node.layer)?.index > 0 ? -w * .018 * layerColors.get(node.layer).index : 0)];
  for (const x of layout.seams) {
    image.append(svg('line', { x1: x, x2: x, y1: top, y2: top + height, stroke: inks.seam,
      'stroke-dasharray': `${width*.007} ${width*.009}`, 'stroke-width': width*.0011 }));
  }
  for (const y of layout.y_seams ?? []) {
    image.append(svg('line',{x1:left,x2:left+width,y1:-y,y2:-y,stroke:inks.seam,
      'stroke-dasharray':`${width*.007} ${width*.009}`,'stroke-width':width*.0011}));
  }
  if (layout.show_die) {
    const [xa,ya,xb,yb]=layout.boundary;
    image.append(svg('rect',{x:xa,y:-yb,width:xb-xa,height:yb-ya,fill:'none',
      stroke:inks.dark,'stroke-width':width*.002}));
  }
  for (const ip of layout.ip_boxes ?? []) {
    const [xa,ya,xb,yb]=ip.box;
    const color=ip.domain==='core'?'#9b4f37':'#276878';
    image.append(title(svg('rect',{x:xa,y:-yb,width:xb-xa,height:yb-ya,fill:color,
      'fill-opacity':.11,stroke:color,'stroke-width':width*.0015}),`${ip.name} · ${ip.domain}`));
    image.append(svg('text',{x:xa+width*.005,y:-yb+width*.022,fill:inks.dark,'font-size':width*.021},ip.name));
  }
  for (const rect of layout.rectangles) {
    if (!visible.has(rect.layer)) continue;
    const [x, y, xEnd, yEnd] = rect.box;
    const fill = rect.role === 'obstacle' ? '#665f52' : rect.role === 'terminal' ? inks.dark : layerColors.get(rect.layer)?.color;
    image.append(title(svg('rect', { x, y: -yEnd, width: xEnd-x, height: yEnd-y, fill,
      opacity: mode === 'layout' ? .86 : .3 }),
    `${rect.layer} ${rect.net} · ${rect.box.join(', ')} DBU`));
  }
  const scaleUm = 10 ** Math.floor(Math.log10(width * layout.dbu_nm / 4000));
  const barX = left + .04 * width;
  const barY = top + .92 * height;
  image.append(svg('line', {x1:barX,x2:barX+scaleUm*1000/layout.dbu_nm,y1:barY,y2:barY,
    stroke:inks.dark,'stroke-width':.002*width}));
  image.append(svg('text',{x:barX,y:barY-.008*width,fill:inks.dark,'font-size':.023*width},`${scaleUm} µm`));
  if (mode === 'layout') return image;

  if (mode === 'voltage') {
    layout.nodes.forEach((node, i) => {
      if (!visible.has(node.layer)) return;
      const [cx, cy] = point(node);
      const voltage = observation.voltage[i];
      const nominal = node.nominal_v;
      const color = voltageColor(voltage, nominal, settings.maxVoltageDeviation);
      image.append(title(svg('circle', { cx, cy, r: width * .009,
        fill: color, stroke: inks.dark, 'stroke-width': width*.0012 }),
      `${node.name} · ${fmt(voltage, 6)} V · ${fmt(nominal, 3)} V nominal · ${fmt(1000*(voltage-nominal), 3)} mV deviation`));
    });
    return image;
  }
  layout.edges.forEach((edge, i) => {
    if (!visible.has(edge.layer) || !visible.has(layout.nodes[edge.a].layer) || !visible.has(layout.nodes[edge.b].layer)) return;
    const [a, b] = [point(layout.nodes[edge.a]), point(layout.nodes[edge.b])];
    const current = observation.current_ma[i];
    const ratio = Math.abs(current) / edge.capacity_ma;
    const color = mode === 'utilization' ? (ratio > 1 ? '#a52226' : ratio >= .8 ? '#9a5615' : '#21654c')
      : current < 0 ? inks.cool : inks.warm;
    const weight = width * (mode === 'current' ? .0018 + .004*Math.abs(current)/settings.maxCurrent : .0035);
    const tip = `${edge.layer} · ${fmt(current)} mA signed · ${fmt(100 * ratio, 1)}% of ${fmt(edge.capacity_ma)} mA`;
    image.append(title(svg('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: color,
      'stroke-width': weight, 'stroke-linecap': 'round' }), tip));
    if (mode === 'current' && current !== 0) {
      const dx = b[0] - a[0], dy = b[1] - a[1], length = Math.hypot(dx, dy);
      const u = Math.sign(current) * dx / length, v = Math.sign(current) * dy / length;
      const x = (a[0]+b[0])/2, y = (a[1]+b[1])/2;
      const size = Math.min(width * .012, length * .35);
      image.append(title(svg('path', { d: `M ${x+u*size} ${y+v*size} L ${x-u*size+v*size*.6} ${y-v*size-u*size*.6}
        L ${x-u*size-v*size*.6} ${y-v*size+u*size*.6} Z`, fill: color }), tip));
    }
  });
  return image;
}

function pane(row, layouts, scenario, settings, box) {
  const figure = el('figure');
  figure.className = 'result-plan';
  figure.append(el('figcaption', row.label));
  if (!row.layout) {
    const reason = row.status === 'search-exhausted' ? 'The search produced no verified full-demand design.' : 'No feasible layout to display.';
    figure.append(el('p', `${labels[row.status]}. ${reason}${row.alpha_reached > 0 ? ` Accepted demand reached ${fmt(row.alpha_reached*100,0)}%.` : ''}`));
    return figure;
  }
  const layout = layouts[row.layout];
  const observation = row.observations[scenario];
  figure.append(el('p', `${labels[row.status]} · ${fmt(observation.delivered_v,5)} V minimum delivered in this scenario`));
  if (row.limiting_voltage) {
    figure.append(el('p', `Limiting IP: ${row.limiting_voltage.ip} in ${row.limiting_voltage.scenario}. Peak utilization: ${fmt(row.peak_utilization*100,1)}% on ${row.limiting_current.net} ${row.limiting_current.layer}.`));
  }
  figure.append(plan(layout, observation, settings, box, row.label));
  const hasNominals = layout.nodes.some(node=>node.nominal_v!=null);
  const details = el('details');
  details.append(el('summary', 'Inspect node and branch values'),
    table('Node voltages', ['Node', 'Layer', 'Voltage (V)', ...(hasNominals ? ['Nominal (V)', 'Deviation (mV)'] : [])],
      layout.nodes.map((node,i)=> {
        const voltage=observation.voltage[i];
        const nominal=node.nominal_v;
        return [node.name,node.layer,fmt(voltage,6),...(hasNominals ? [fmt(nominal,3),fmt((voltage-nominal)*1000,3)] : [])];
      })),
    table('Oriented branch values', ['Branch', 'Signed current (mA)', 'Capacity (mA)', 'Utilization'], layout.edges.map((edge,i)=>{
      const a=layout.nodes[edge.a], b=layout.nodes[edge.b];
      const current=observation.current_ma[i];
      return [`${edge.layer}: ${a.name} → ${b.name}`,fmt(current,5),fmt(edge.capacity_ma,5),`${fmt(Math.abs(current)/edge.capacity_ma*100,2)}%`];
    })));
  if (observation.loads) {
    details.append(table('IP differential voltages',['IP','Delivered (V)','Required (V)','Margin (mV)'],
      observation.loads.map(r=>[r.ip,fmt(r.voltage,6),fmt(r.floor,6),fmt(r.margin_mv)])));
  }
  const provenance = el('p', `KLayout readback · ${layout.dbu_nm} nm/DBU · GDS ${layout.gds}`);
  provenance.className = 'result-source';
  figure.append(details,provenance);
  return figure;
}

async function setup(host) {
  const data = await fetch(host.querySelector('[data-evidence]').href, {cache:'no-cache'}).then(response => {
    if (!response.ok) throw new Error('Evidence fetch failed');
    return response.json();
  });
  if (data.schema !== 1) throw new Error('Unsupported evidence schema');
  const timingLink=host.querySelector('[data-timing]');
  const timings=timingLink ? await fetch(timingLink.href,{cache:'no-cache'}).then(response => {
    if (!response.ok) throw new Error('Timing evidence fetch failed');
    return response.json();
  }) : null;
  host.querySelector('[data-canvas]').hidden = false;
  const get = key => host.querySelector(`[data-${key}]`);
  const fixture = get('fixture'), scenario = get('scenario'), first = get('first'), second = get('second');
  const indicators = {
    voltage: [['Supply voltage drop',inks.warm],['Return voltage rise',inks.cool]],
    current: [['Positive along listed branch',inks.warm],['Negative along listed branch',inks.cool]],
    utilization: [['Below 80%','#21654c'],['80–100%','#9a5615'],['Above 100%','#a52226']],
  };
  let layerColors = new Map();
  function render(viewOnly = false) {
    const current = data.cases.find(c=>c.id===fixture.value);
    const rows = [first,second].map(select=>current.methods.find(row=>row.id===select.value));
    const visible = new Set([...host.querySelectorAll('[data-layer]:checked')].map(box=>box.value));
    const settings = { mode:get('mode').value, visible, layerColors, zoom:Number(get('zoom').value),
      focus:Number(get('pan').value)/100, vertical:Number(get('vertical').value)/100 };
    const plotted = rows.filter(row=>row.layout).map(row=>({
      observation:row.observations[scenario.value], nodes:data.layouts[row.layout].nodes,
    }));
    settings.maxCurrent = Math.max(.001,...plotted.flatMap(({observation})=>observation.current_ma.map(Math.abs)));
    settings.maxVoltageDeviation = Math.max(.000001,...plotted.flatMap(({observation,nodes})=>
      observation.voltage.map((v,i)=>Math.abs(v-nodes[i].nominal_v))));
    get('case-note').textContent = (current.split ? `${words(current.split)} fixture. ` : '') + current.explanation;
    const legend = get('legend');
    const entries = settings.mode==='layout' ? [...layerColors].map(([label,{color}])=>[label,color]) : indicators[settings.mode];
    legend.replaceChildren(...entries.map(([label,color]) => {
      const swatch=el('i'), item=el('span',label);
      swatch.style.backgroundColor=color;
      item.prepend(swatch);
      return item;
    }));
    get('display-note').textContent = settings.mode === 'layout'
      ? 'Rectangles are shown at GDS scale. Outlines mark placed IPs and the die.'
      : `${settings.mode === 'voltage' ? `Darkest markers represent ${fmt(1000*settings.maxVoltageDeviation,2)} mV deviation from each node’s nominal rail.`
        : settings.mode === 'current' ? `Stroke width encodes current magnitude up to ${fmt(settings.maxCurrent,3)} mA.`
        : 'Percentages use the selected layout’s branch capacities.'} Both panels share the scale. Electrical markers on different layers are offset for legibility.`;
    const box = fullBox(rows.filter(row=>row.layout).map(row=>data.layouts[row.layout]));
    if (viewOnly) {
      rows.forEach((row,index) => {
        if (!row.layout) return;
        const old = get('plans').children[index].querySelector('svg');
        old.replaceWith(plan(data.layouts[row.layout],row.observations[scenario.value],settings,box,row.label));
      });
      return;
    }
    get('plans').replaceChildren(...rows.map(row=>pane(row,data.layouts,scenario.value,settings,box)));
    const columns = ['Method','Status','Metal area (µm²)','Worst margin (mV)','Runtime (ms)','Electrical probes'];
    if (timings) columns.push('Preprocess (ms)','Verification (ms)','Via cuts','Peak utilization');
    const measurements=timings?.methods[current.id];
    get('metrics').replaceChildren(table('Full-workload benchmark comparison',columns,current.methods.map(row=>[
      row.label,labels[row.status],fmt(row.area,4),fmt(row.margin_mv,3),fmt(measurements ? measurements[row.id].total_s*1000 : row.runtime_ms,3),row.probes ?? '—',
      ...(measurements ? [fmt(measurements[row.id].preprocessing_s*1000),fmt(measurements[row.id].verification_s*1000),
        row.vias ?? '—',row.peak_utilization==null?'—':`${fmt(row.peak_utilization*100,1)}%`] : []),
    ])));
    get('time-note').textContent = (current.shared_runtime_ms == null ? '' :
      `Shared run median: ${fmt(current.shared_runtime_ms,2)} ms. `) + data.time_note;
    const details=el('details');
    details.append(el('summary','Inspect generation diagnostics'),
      table('Candidate diagnostics',['Method','Width index','Array index','Outcome'],
        rows.flatMap(row=>row.diagnostics.map(d=>[row.label,d.width_choice ?? '—',d.array_choice ?? '—',
          typeof d==='string' ? d : d.rejected ?? `Margin ${fmt(1000*d.margin_v)} mV · ${fmt(100*d.utilization,2)}% utilization`]))));
    get('diagnostics').replaceChildren(details);
    get('status').textContent = `${words(current.id)} · ${scenario.options[scenario.selectedIndex].textContent}`;
  }
  function changeCase() {
    const current = data.cases.find(c=>c.id===fixture.value);
    const methods = current.methods.map(row=>[row.id,row.label]);
    setOptions(scenario,Object.entries(current.scenarios).map(([id,value])=>[id,`${words(id)} · ${value}`]),
      Object.keys(current.scenarios).find(id=>id.toLowerCase()==='peak'));
    const names = [...new Set(current.methods.filter(row=>row.layout)
      .flatMap(row=>data.layouts[row.layout].rectangles.map(rect=>rect.layer)))];
    layerColors = new Map(names.map((name,index)=>[name,{index,color:palette[index%palette.length]}]));
    get('layer-controls').replaceChildren(...names.map(name=>{
      const label=el('label'); const check=el('input');
      check.type='checkbox'; check.value=name; check.checked=true; check.dataset.layer='';
      check.addEventListener('change',()=>render(true));
      label.append(check,document.createTextNode(' '+name));
      return label;
    }));
    setOptions(first,methods,'adapted');
    setOptions(second,methods,'uniform');
    render();
  }
  get('scope').textContent = data.note;
  setOptions(fixture,data.cases.map(item=>[item.id,words(item.id)]),data.default_case);
  fixture.addEventListener('change',changeCase);
  for (const control of host.querySelectorAll('select:not([data-fixture]), input')) {
    control.addEventListener(control.type==='range'?'input':'change',()=>{
      render(control instanceof HTMLInputElement || control === get('mode'));
    });
  }
  changeCase();
}

for (const host of document.querySelectorAll('[data-result-viewer]')) {
  setup(host).catch(error => {
    console.error(error);
    host.querySelector('[data-status]').textContent = 'The interactive evidence could not be loaded. The study and reproduction files remain available.';
  });
}
