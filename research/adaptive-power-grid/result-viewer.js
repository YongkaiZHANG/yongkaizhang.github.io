const layers = { M1: '#a74327', M2: '#14657b', V1: '#6f437b' };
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

function nominalVoltage(node, voltage) {
  // 004A and 004B have archived single-supply display records.
  return node.nominal_v ?? (voltage >= .5 ? 1 : 0);
}

function voltageColor(voltage, nominal, scale) {
  const high = nominal > 0;
  const fraction = Math.min(1, Math.abs(voltage - nominal) / scale);
  const a = high ? [244, 176, 142] : [151, 212, 228];
  const b = high ? [125, 31, 24] : [13, 69, 104];
  return `rgb(${a.map((value,i)=>Math.round(value+(b[i]-value)*fraction)).join(',')})`;
}

function plan(layout, observation, settings, box, name) {
  const { zoom, focus, vertical, mode, visible } = settings;
  const [x0, y0, x1, y1] = box;
  const w = Math.max(1, x1 - x0);
  const h = Math.max(w / 2.2, y1 - y0);
  const width = w * 1.09 / zoom;
  const height = h * 1.15 / zoom;
  const left = (x0 + x1 - width) / 2 + w * (focus - .5) * (1 - 1 / zoom);
  const top = -(y0 + y1 + height) / 2 - h * (vertical - .5) * (1 - 1 / zoom);
  const image = svg('svg', { viewBox: [left, top, width, height].join(' '), role: 'img',
    'aria-label': `${name} GDS layout, ${mode} view` });
  const point = node => [node.x, -node.y + (mode !== 'layout' && node.layer === 'M2' ? -w * .022 : 0)];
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
    const fill = rect.role === 'obstacle' ? '#665f52' : rect.role === 'terminal' ? inks.dark : layers[rect.layer];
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
      const nominal = nominalVoltage(node, voltage);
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

function guardPlot(series, host) {
  host.replaceChildren();
  if (!series.length) return;
  const active = series.filter(s => s.rows.length);
  if (!active.length) return;
  host.append(el('h3', 'Current-capacity guardband sensitivity'));
  const all = active.flatMap(s => s.rows);
  const maxX = Math.max(...all.map(x => x.derating)) * 100;
  const maxY = Math.max(110, Math.ceil(Math.max(...all.map(x => x.fixed_utilization))*5)*20);
  const y = n => 180 - 143*n/maxY;
  const x = n => 62 + 454*n/maxX;
  const image = svg('svg', { viewBox: '0 0 570 239', role: 'img', 'aria-label': 'Maximum fixed-layout utilization versus capacity derating' });
  image.append(svg('path', {d:'M 62 37 V 180 H 516', stroke:inks.dark, fill:'none'}));
  for (const tick of [0, 50, 100, maxY].filter((v, i, a) => a.indexOf(v) === i)) {
    image.append(svg('text',{x:55,y:y(tick)+4,'text-anchor':'end',fill:inks.dark,'font-size':13},`${tick}%`));
  }
  image.append(svg('line',{x1:62,x2:516,y1:y(100),y2:y(100),stroke:'#8a4c30','stroke-dasharray':'5 5'}));
  for (const tick of [...new Set(all.map(r => r.derating*100))]) {
    const label = svg('text',{x:x(tick),y:193,'text-anchor':'end',fill:inks.dark,'font-size':13,
      transform:`rotate(-45 ${x(tick)} 193)`},`${tick}%`);
    image.append(label);
  }
  image.append(svg('text',{x:286,y:230,'text-anchor':'middle',fill:inks.dark,'font-size':15},'Capacity derating'));
  image.append(svg('text',{x:62,y:24,fill:inks.dark,'font-size':15},'Peak fixed-layout utilization'));
  active.forEach(({label, rows}, index) => {
    const color = index ? inks.warm : inks.cool;
    const positions = rows.map(r => [x(r.derating*100), y(r.fixed_utilization*100)]);
    image.append(svg('polyline',{points:positions.map(p=>p.join(',')).join(' '),fill:'none',stroke:color,
      'stroke-width':2,'stroke-dasharray':index ? '5 3' : ''}));
    rows.forEach((row,i) => {
      image.append(title(svg('circle',{cx:positions[i][0],cy:positions[i][1],r:3.6,fill:color}),
        `${label}: ${fmt(row.fixed_utilization*100,1)}% at ${fmt(row.derating*100,0)}% derating`));
    });
  });
  const figure = el('figure');
  figure.className = 'result-plot';
  figure.append(image);
  host.append(figure, table('Guardband values', ['Layout', 'Derating', 'Peak utilization', 'Feasible layouts', 'Reoptimized area (µm²)'],
    active.flatMap(({label,rows}) => rows.map(row => [label,`${fmt(row.derating*100,0)}%`,`${fmt(row.fixed_utilization*100,2)}%`,
      row.feasible_count ?? '—',fmt(row.area,4)]))));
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
        const nominal=nominalVoltage(node,voltage);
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

function tradeoff(host, rows, dbuNm) {
  host.replaceChildren();
  const colors=['#145a79','#a13a25'];
  const points=rows.flatMap((row,method)=>(row.history ?? []).filter(x=>x.area_dbu2!=null)
    .map(x=>({...x,method,label:row.label,area:x.area_dbu2*(dbuNm/1000)**2,margin:x.minimum_margin_v*1000})));
  if (!points.length) return;
  host.append(el('h3','Metal area versus voltage margin'));
  const minA=Math.min(...points.map(p=>p.area)), maxA=Math.max(...points.map(p=>p.area));
  const minV=Math.min(0,...points.map(p=>p.margin)), maxV=Math.max(0,...points.map(p=>p.margin));
  const x=v=>66+465*(v-minA)/Math.max(.001,maxA-minA);
  const y=v=>195-146*(v-minV)/Math.max(.001,maxV-minV);
  const plot=svg('svg',{viewBox:'0 0 570 247',role:'img','aria-label':'Measured candidate metal area versus worst IP margin'});
  plot.append(svg('path',{d:'M66 49 V195 H531',stroke:inks.dark,fill:'none'}));
  plot.append(svg('line',{x1:66,x2:531,y1:y(0),y2:y(0),stroke:'#7d542d','stroke-dasharray':'5 5'}));
  for (const tick of [...new Set([minV,0,maxV])]) {
    plot.append(svg('text',{x:60,y:y(tick)+4,'text-anchor':'end',fill:inks.dark,'font-size':13},fmt(tick,1)));
  }
  for (const tick of [...new Set([minA,maxA])]) {
    plot.append(svg('text',{x:x(tick),y:214,'text-anchor':'middle',fill:inks.dark,'font-size':13},fmt(tick,2)));
  }
  plot.append(svg('text',{x:66,y:26,fill:inks.dark,'font-size':15},'Worst IP margin (mV)'),
    svg('text',{x:295,y:241,'text-anchor':'middle',fill:inks.dark,'font-size':15},'Metal area (µm²)'));
  points.forEach(p=>plot.append(title(svg('circle',{cx:x(p.area),cy:y(p.margin),r:p.accepted?5:3,
    fill:p.feasible?colors[p.method]:'#f7f5ec',stroke:colors[p.method],'stroke-width':1.6}),
    `${p.label}: ${p.edit} · ${fmt(p.area,3)} µm² · ${fmt(p.margin,2)} mV`)));
  const figure=el('figure');
  figure.className='result-plot';
  figure.append(plot,el('figcaption',`Blue: ${rows[0].label}. Rust: ${rows[1].label}. Filled markers passed every electrical limit.`));
  host.append(figure);
  const details=el('details');
  details.append(el('summary','Inspect measured candidate history'),
    table('Generated candidate history',['Method and edit','Area (µm²)','Worst margin (mV)','Decision'],
      rows.flatMap(row=>row.history.map(p=>[`${row.label} · ${p.edit}`,fmt(p.area_dbu2==null?null:p.area_dbu2*(dbuNm/1000)**2,4),
      fmt(p.minimum_margin_v==null?null:p.minimum_margin_v*1000),p.rejection ?? (p.accepted?'Accepted':'Retained incumbent')]))));
  host.append(details);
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
    layout: [['M1',layers.M1],['M2',layers.M2],['V1 cut',layers.V1],['Tile seam',inks.seam],
      ...(data.study==='004C' ? [['CORE IP','#9b4f37'],['I/O IP','#276878']] : [])],
    voltage: [['Supply voltage drop',inks.warm],['Return voltage rise',inks.cool]],
    current: [['Positive along listed branch',inks.warm],['Negative along listed branch',inks.cool]],
    utilization: [['Below 80%','#21654c'],['80–100%','#9a5615'],['Above 100%','#a52226']],
  };
  function render(viewOnly = false) {
    const current = data.cases.find(c=>c.id===fixture.value);
    const rows = [first,second].map(select=>current.methods.find(row=>row.id===select.value));
    const visible = new Set([...host.querySelectorAll('[data-layer]:checked')].map(box=>box.value));
    const settings = { mode:get('mode').value, visible, zoom:Number(get('zoom').value),
      focus:Number(get('pan').value)/100, vertical:Number(get('vertical').value)/100 };
    const plotted = rows.filter(row=>row.layout).map(row=>({
      observation:row.observations[scenario.value], nodes:data.layouts[row.layout].nodes,
    }));
    settings.maxCurrent = Math.max(.001,...plotted.flatMap(({observation})=>observation.current_ma.map(Math.abs)));
    settings.maxVoltageDeviation = Math.max(.000001,...plotted.flatMap(({observation,nodes})=>
      observation.voltage.map((v,i)=>Math.abs(v-nominalVoltage(nodes[i],v)))));
    get('case-note').textContent = (current.split ? `${words(current.split)} fixture. ` : '') + current.explanation;
    const legend = get('legend');
    legend.replaceChildren(...indicators[settings.mode].map(([label,color]) => {
      const swatch=el('i'), item=el('span',label);
      swatch.style.backgroundColor=color;
      item.prepend(swatch);
      return item;
    }));
    get('display-note').textContent = settings.mode === 'layout'
      ? 'Rectangles are shown at GDS scale. Dashed lines mark tile seams.'
      : `${settings.mode === 'voltage' ? `Darkest markers represent ${fmt(1000*settings.maxVoltageDeviation,2)} mV deviation from each node’s nominal rail.`
        : settings.mode === 'current' ? `Stroke width encodes current magnitude up to ${fmt(settings.maxCurrent,3)} mA.`
        : 'Percentages use the selected layout’s branch capacities.'} Both panels share the scale. M2 electrical markers are offset for legibility.`;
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
    if (data.study==='004A') columns.push('Assignments');
    if (timings) columns.push('Preprocess (ms)','Verification (ms)','Via cuts','Peak utilization','Peak Python (KiB)','Generated');
    const measurements=timings?.methods[current.id];
    get('metrics').replaceChildren(table('Full-workload benchmark comparison',columns,current.methods.map(row=>[
      row.label,labels[row.status],fmt(row.area,4),fmt(row.margin_mv,3),fmt(measurements ? measurements[row.id].total_s*1000 : row.runtime_ms,3),row.probes ?? '—',
      ...(data.study==='004A' ? [row.assignments ?? '—'] : []),
      ...(measurements ? [fmt(measurements[row.id].preprocessing_s*1000),fmt(measurements[row.id].verification_s*1000),
        row.vias ?? '—',row.peak_utilization==null?'—':`${fmt(row.peak_utilization*100,1)}%`,
        fmt(measurements[row.id].traced_peak_bytes/1024,1),row.generated] : []),
    ])));
    get('time-note').textContent = (current.shared_runtime_ms == null ? '' :
      `Shared run median: ${fmt(current.shared_runtime_ms,2)} ms. `) + data.time_note;
    if (get('tradeoff')) {
      tradeoff(get('tradeoff'),rows,data.dbu_nm);
      const eco=Object.entries(measurements).filter(([,measure])=>measure.eco);
      if (eco.length) {
        get('tradeoff').append(table('Measured load-only ECO',['Method','Edit','Warm (ms)','Cold (ms)','Worst margin (mV)'],
          eco.map(([id,m])=>{
            const row=current.methods.find(c=>c.id===id);
            return [row.label,row.eco.edit,fmt(m.eco.warm_s*1000),fmt(m.eco.cold_s*1000),fmt(row.eco.margin_mv)];
          })));
      }
    }
    guardPlot(data.study==='004A' ? [{label:'Nominal topology',rows:current.guardband}] :
      [...new Map(rows.map(row=>[row.id,{label:row.label,rows:row.guardband ?? []}])).values()],get('guard'));
    get('status').textContent = `${words(current.id)} · ${scenario.options[scenario.selectedIndex].textContent}`;
  }
  function changeCase() {
    const current = data.cases.find(c=>c.id===fixture.value);
    const methods = current.methods.map(row=>[row.id,row.label]);
    setOptions(scenario,Object.entries(current.scenarios).map(([id,value])=>[id,`${words(id)} · ${value}`]),
      Object.keys(current.scenarios).find(id=>id.toLowerCase()==='peak'));
    setOptions(first,methods,data.study==='004A' ? 'topology' : 'uniform');
    setOptions(second,methods,data.study==='004C' ? 'adjoint' : data.study==='004B' ? 'exhaustive_reference' :
      (current.methods.find(row=>row.id.startsWith('guard-'))?.id ?? 'width_only'));
    render();
  }
  get('scope').textContent = data.note;
  setOptions(fixture,data.cases.map(item=>[item.id,words(item.id)]),data.study==='004C'?'shared-trunks':data.study==='004B'?'parallel-recovery':'freepdk45-rectangles');
  fixture.addEventListener('change',changeCase);
  for (const control of host.querySelectorAll('select:not([data-fixture]), input')) {
    control.addEventListener(control.type==='range'?'input':'change',()=>{
      render(control instanceof HTMLInputElement || control === get('mode'));
    });
  }
  changeCase();
}

for (const host of document.querySelectorAll('[data-result-viewer]')) {
  // Loading the plots changes the offset of later sections after initial fragment navigation.
  const target = document.getElementById(location.hash.slice(1));
  setup(host).then(() => {
    if (target?.matches('section') && target.id === location.hash.slice(1) &&
        (host.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING)) {
      target.scrollIntoView({behavior: 'instant'});
    }
  }).catch(error => {
    console.error(error);
    host.querySelector('[data-status]').textContent = 'The interactive evidence could not be loaded. The study and reproduction files remain available.';
  });
}
