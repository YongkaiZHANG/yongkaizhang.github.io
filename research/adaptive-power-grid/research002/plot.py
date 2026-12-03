"""Generate site-sized SVG evidence figures from the recorded numerical run."""

from pathlib import Path
import json

import matplotlib

matplotlib.use('svg')
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np

HERE = Path(__file__).parent
RESULT = json.loads((HERE/'results.json').read_text())
BEFORE,AFTER = (RESULT['exemplar'][name] for name in ('before','after'))
TEAL, COPPER, BLUE, INK = '#28645c', '#9d432b', '#49648a', '#2c251e'
PAPER = '#fffdfa'

plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'svg.hashsalt':'portfolio-r002',
                     'figure.facecolor':PAPER,'axes.facecolor':PAPER,'text.color':INK,
                     'axes.labelcolor':INK,'xtick.color':INK,'ytick.color':INK,
                     'axes.spines.top':False,'axes.spines.right':False})


def save(fig,name,title):
    path = HERE/'figures'/f'{name}.svg'
    fig.savefig(path,metadata={'Title':title,'Date':None})
    path.write_text('\n'.join(line.rstrip() for line in path.read_text().splitlines())+'\n')
    plt.close(fig)


def voltage():
    assert BEFORE['witness_z'] == AFTER['witness_z']
    fig,axes = plt.subplots(2,2,figsize=(6.55,5.25),layout='constrained')
    node_data = [(snapshot,np.asarray(snapshot['voltage_V'])) for snapshot in (BEFORE,AFTER)]
    maximum = max(max(1000*(1-v[i] if rail=='VDD' else v[i])
                      for i,(rail,layer,_,_) in enumerate(snapshot['nodes']) if layer=='M1')
                  for snapshot,v in node_data)
    for k,(snapshot, volts) in enumerate(node_data):
        for j,rail in enumerate(('VDD','VSS')):
            tile = np.full((8,8),np.nan)
            for i,(net,layer,x,y) in enumerate(snapshot['nodes']):
                if net==rail and layer=='M1':
                    tile[y,x] = 1000*(1-volts[i] if rail=='VDD' else volts[i])
            axis = axes[j,k]
            image = axis.imshow(tile,origin='lower',interpolation='none',cmap='viridis',
                                vmin=0,vmax=maximum,extent=(-.5,7.5,-.5,7.5))
            axis.set(xticks=[0,2,4,6],yticks=[0,2,4,6],xlabel='Grid column' if j==1 else '',
                     ylabel='Grid row' if k==0 else '')
            axis.set_title(('Uniform · ' if k==0 else 'Edited · ')+('VDD drop' if j==0 else 'VSS rise'),size=10)
    fig.colorbar(image,ax=axes,label='Voltage deviation (mV)')
    save(fig,'voltages','M1 node voltage deviations before and after the topology study')


def geometry():
    fig,axes = plt.subplots(1,2,figsize=(7.1,3.55),layout='constrained')
    pitch,offset = 12,5
    for axis,snapshot,title in zip(axes,(BEFORE,AFTER),('Uniform baseline','After sizing and topology edits')):
        for wire in snapshot['wire_shapes']:
            x,y,xx,yy = wire['box']
            axis.add_patch(Rectangle((x,y),xx-x,yy-y,linewidth=0,
                                     facecolor=BLUE if wire['rail']=='VSS' else TEAL,
                                     alpha=.75 if wire['layer']=='M1' else .45))
        for x,y in snapshot['blocked_cells']:
            axis.add_patch(Rectangle((x*pitch-2,y*pitch-2),offset+4,offset+4,
                                     facecolor='#eee0d5',edgecolor=COPPER,hatch='///',linewidth=.7))
        points = np.asarray(snapshot['node_xy_um'])
        if snapshot is AFTER:
            removed = [(edge['u'],edge['v']) for edge,old,new in zip(snapshot['edges'],BEFORE['levels'],AFTER['levels'])
                       if old and not new and edge['layer']!='V12']
            for u,v in removed:
                axis.plot(*points[[u,v]].T,ls='--',color=COPPER,lw=1.5)
            vias = [edge['u'] for edge,old,new in zip(snapshot['edges'],BEFORE['levels'],AFTER['levels'])
                    if old and not new and edge['layer']=='V12']
            if vias:
                axis.scatter(*points[vias].T,marker='x',s=27,color=COPPER)
        source = [r['node'] for r in snapshot['sources']]
        axis.scatter(*points[source].T,s=15,marker='s',edgecolors=INK,facecolors='white',linewidths=.6)
        ip_nodes = sorted({i for item in snapshot['ips'] for i in item['ports']})
        axis.scatter(*points[ip_nodes].T,s=11,marker='o',color=INK,linewidths=0)
        axis.set(xlim=(-4,94),ylim=(-4,94),aspect='equal',xlabel='x (µm)',ylabel='y (µm)',title=title)
    legend = [Line2D([0],[0],color=c,lw=2,label=label) for c,label in
              ((TEAL,'VDD'),(BLUE,'VSS'),(COPPER,'Removal mark'))]
    fig.legend(handles=legend,loc='outside lower center',ncols=3,frameon=False)
    save(fig,'geometry','Accepted physical resource geometry')


def currents():
    fig,axes = plt.subplots(1,2,figsize=(6.8,3.55),layout='constrained')
    edge = list(zip(AFTER['edges'],AFTER['edge_current_A'],AFTER['levels']))
    vmax = max(abs(a) for e,a,l in edge if l and e['layer']!='V12')*1000
    norm = TwoSlopeNorm(vmin=-vmax,vcenter=0,vmax=vmax)
    xy = np.asarray(AFTER['node_xy_um'])
    for net,axis in zip(('VDD','VSS'),axes):
        for record,value,level in edge:
            if not level or record['rail']!=net or record['layer']=='V12':
                continue
            segment = xy[[record['u'],record['v']]]
            (x,y),(xx,yy) = segment
            col = plt.get_cmap('RdBu_r')(norm(value*1000))
            axis.plot([x,xx],[y,yy],color=col,lw=.7+1.6*abs(value)*1000/vmax,ls='-' if value>=0 else '--')
        high_vias = sorted(((value,record['u']) for record,value,level in edge
                            if level and record['rail']==net and record['layer']=='V12'),
                           key=lambda item:-abs(item[0]))[:5]
        for value,node in high_vias:
            axis.scatter(*xy[node],marker='^' if value>=0 else 'v',s=30,facecolor=PAPER,
                         linewidths=.9,edgecolor=INK,zorder=4)
        axis.set(xlim=(-4,94),ylim=(-4,94),aspect='equal',xlabel='x (µm)',ylabel='y (µm)',title=net)
    fig.colorbar(plt.cm.ScalarMappable(norm=norm,cmap='RdBu_r'),ax=axes,label='Signed metal current (mA)')
    handles = [Line2D([0],[0],marker=m,markerfacecolor=PAPER,color=INK,label=label,linestyle='none')
               for m,label in [('^','Via M1 → M2'),('v','Via M2 → M1')]]
    fig.legend(handles=handles,loc='outside lower center',ncols=2,frameon=False,fontsize=9)
    save(fig,'currents','Signed metal currents on the reproduced edited mesh')


def cost_and_merit():
    first = RESULT['cases'][0]
    fig,axes = plt.subplots(1,2,figsize=(7.2,3.6),layout='constrained')
    axis,repair = axes
    for name,color,caption in [('current',BLUE,'Current-driven'),('hotspot',COPPER,'Hotspot'),('adjoint',TEAL,'Adjoint')]:
        hist = first[name]['history']
        axis.step([r['trials'] for r in hist]+[first[name]['trials']],
                  [r['cost_equivalent_um2'] for r in hist]+[hist[-1]['cost_equivalent_um2']],
                  where='post',color=color,label=caption)
        stress = first['reinforcement'][name]['history']
        repair.step([r['trials'] for r in stress]+[first['reinforcement'][name]['trials']],
                    [r['merit'] for r in stress]+[stress[-1]['merit']],where='post',color=color)
    for name,style,caption in [('topology','-.','Topology phase'),('extra_sizing_control','--','Extra sizing')]:
        series = first[name]
        hist = series['history']
        offset = first['adjoint']['trials']
        axis.step([r['trials']+offset for r in hist]+[series['trials']+offset],
                  [r['cost_equivalent_um2'] for r in hist]+[hist[-1]['cost_equivalent_um2']],
                  where='post',color=INK,ls=style,label=caption)
    axis.axvline(first['adjoint']['trials'],color='#b9a597',lw=1,ls=':')
    axis.set(xlabel='Exact candidate probes',ylabel='Cost (equivalent µm²)',title='Feasible-start resource trace')
    repair.set(xlabel='Exact candidate probes',ylabel='Positive normalized repair merit',title='Weakened-via repair')
    for ax in axes:
        ax.grid(axis='y',color='#e5ddd3')
        ax.set_axisbelow(True)
    fig.legend(handles=axis.lines[:5],loc='outside lower center',ncols=3,frameon=False)
    save(fig,'search','Exact-evaluation cost and violation traces')


def timing():
    rows = [r['scaling'] for r in RESULT['cases']]+[RESULT['higher_port_count']]
    fig,axis = plt.subplots(figsize=(6.9,3.6),layout='constrained')
    x = np.arange(len(rows))
    for j,(key,label,color,style) in enumerate([('flat','Flat',TEAL,'o-'),
        ('cached_contract','Cached + preparation',BLUE,'s--'),('fresh_contract','Recompile each map',COPPER,'^:')]):
        axis.plot(x,[result['measured_total_ms'][key] for result in rows],style,color=color,label=label)
    axis.set(xlabel='Fixture and port count',ylabel='Total for 25 maps (ms, log scale)',
             xticks=x,xticklabels=['8×8 s7\n4 ports','8×8 s19\n4 ports','16×16\n4 ports','32×32\n4 ports','16×16\n12 ports'],
             yscale='log')
    axis.grid(axis='y',which='both',color='#e5ddd3')
    axis.set_axisbelow(True)
    axis.legend(frameon=False,loc='upper left',fontsize=8)
    save(fig,'timing','End-to-end flat and contract timing with preparation')


if __name__ == '__main__':
    for draw in (voltage,geometry,currents,cost_and_merit,timing):
        draw()
