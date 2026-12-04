"""Generate presentation figures from the recorded benchmark and tile manifest."""

from pathlib import Path
import json
from statistics import median

import matplotlib

matplotlib.use('svg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

ROOT=Path(__file__).parent
PAPER='#fffdfa'
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'svg.hashsalt':'portfolio-r003',
                     'figure.facecolor':PAPER,'axes.facecolor':PAPER,'axes.spines.top':False,'axes.spines.right':False})


def save(fig,name,title):
    path=ROOT/'figures'/f'{name}.svg'
    fig.savefig(path,metadata={'Title':title,'Date':None})
    path.write_text('\n'.join(line.rstrip() for line in path.read_text().splitlines())+'\n')
    plt.close(fig)


def performance(data):
    fig,axes=plt.subplots(1,2,figsize=(7.1,3.55),sharey=True,layout='constrained')
    styles=[('superlu','SuperLU','o-','#62594f'),('cholmod_fresh','Fresh CHOLMOD','s--','#8d4736'),
            ('cholmod_symbolic','Symbolic reuse','^-.','#385d89'),('cholmod_update','Guarded rank update','D-','#267266')]
    for axis,kind,title in zip(axes,('independent','sequential'),('Independent edits','Accepted and rejected edits')):
        for method,label,shape,color in styles:
            totals=[median(r['end_to_end_solver_s'] for r in c['traces'][kind]['measurements'][method])*1000
                    for c in data['cases']]
            axis.plot(range(len(totals)),totals,shape,label=label,color=color)
        axis.set(xticks=range(4),xticklabels=['8×8 s7','8×8 s19','16×16','32×32'],title=title,yscale='log')
        axis.grid(axis='y',color='#e5ddd3')
        axis.set_axisbelow(True)
    axes[0].set_ylabel('Median total per 16 edits (ms, log scale)')
    fig.legend(*axes[0].get_legend_handles_labels(),loc='outside lower center',ncols=2,frameon=False)
    save(fig,'solver-traces','Matched sparse-solver traces')


def floorplan(data):
    cfg=json.loads((ROOT/'fixtures.json').read_text())
    figure,axis=plt.subplots(figsize=(6.55,4.0),layout='constrained')
    die=[value/1000 for value in cfg['die']]
    x,y,xx,yy=die
    axis.add_patch(Rectangle((x,y),xx-x,yy-y,facecolor='#f6eee6',edgecolor='#342d27'))
    for i in range(-1,13):
        axis.vlines(i*8.88,y,yy,color='#dbcbba',lw=.6)
    for j in range(-1,8):
        axis.hlines(j*8.88,x,xx,color='#dbcbba',lw=.6)
    for row,color in zip(data['tiles']['8.88']['allocations'],('#28645c','#8d4736','#385d89')):
        for key,dash,alpha in [('reserved','--',.10),('keepout',':',0),('actual','-',.43)]:
            x,y,xx,yy=(v/1000 for v in row[key].values())
            axis.add_patch(Rectangle((x,y),xx-x,yy-y,edgecolor=color,facecolor=color if alpha else 'none',
                                     fill=alpha>0,linestyle=dash,linewidth=1.6,alpha=.7 if alpha==0 else alpha))
            if key=='reserved':
                axis.add_patch(Rectangle((x,y),xx-x,yy-y,edgecolor=color,fill=False,linestyle=dash,lw=1.3))
                axis.annotate(f'{row["instance"]} · {row["tile_count"]} tiles',((x+xx)/2,yy+1.4),
                              ha='center',color=color,fontsize=9)
        for pin in row['pins']:
            x,y,xx,yy=(v/1000 for v in pin['box'].values())
            axis.plot((x+xx)/2,(y+yy)/2,'o',color=color,markersize=3)
    for bl in cfg['blockages']:
        x,y,xx,yy=(n/1000 for n in bl['box'])
        axis.add_patch(Rectangle((x,y),xx-x,yy-y,edgecolor='#634f3f',hatch='///',fill=False))
        axis.annotate(bl['layer']+' blockage',(x,yy+1),fontsize=8)
    axis.set(aspect='equal',xlim=(-3,104),ylim=(-3,64),xlabel='x (µm)',ylabel='y (µm)')
    save(figure,'tile-allocation','Physical tile reservation and synthetic IP placements')


if __name__=='__main__':
    data=json.loads((ROOT/'results.json').read_text())
    performance(data)
    floorplan(data)
