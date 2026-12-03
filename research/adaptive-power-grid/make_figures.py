"""Render publication figures from the saved Research 001 JSON (Matplotlib 3.10.8)."""
import json
from pathlib import Path

import matplotlib

matplotlib.use('svg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

ROOT = Path(__file__).resolve().parent
DATA = json.loads((ROOT / 'pdn_research_001_results.json').read_text())['designs']
ORDER = ['equal_current', 'uniform_robust', 'nominal_optimum', 'two_scenario_optimum']
LABELS = ['Equal I', 'Uniform', 'A only', 'A + B']

plt.rcParams.update({
    'font.family': 'DejaVu Sans', 'font.size': 11, 'axes.spines.top': False,
    'axes.spines.right': False, 'axes.edgecolor': '#51463c', 'text.color': '#30271e',
    'axes.labelcolor': '#30271e', 'xtick.color': '#30271e', 'ytick.color': '#30271e',
    'svg.hashsalt': 'research-001', 'figure.facecolor': '#fffdfa', 'axes.facecolor': '#fffdfa',
})

for filename, ylabel, maximum, tick, threshold, metric in [
    ('load-drop', 'Internal drop (mV)', 35, 10, 20, lambda v: v['internal_drop_mV']),
    ('metal-utilization', 'Maximum external EM (%)', 185, 50, 100, lambda v: 100 * max(v['EM_utilization'])),
    ('metal-area', 'External metal area (µm²)', 4200, 1000, None, None),
]:
    fig, axis = plt.subplots(figsize=(4.8, 3.25), layout='constrained')
    axis.set_xticks(range(len(LABELS)), LABELS)
    axis.tick_params(axis='x', length=0, pad=7)
    axis.set_xlim(-.60, 3.60)
    axis.set_ylim(0, maximum)
    axis.set_ylabel(ylabel)
    axis.yaxis.set_major_locator(MultipleLocator(tick))
    axis.grid(axis='y', color='#e0d9ce', linewidth=.7)
    axis.set_axisbelow(True)
    if metric:
        for index, (scenario, color, hatch) in enumerate([('A', '#2a655d', None), ('B', '#963b14', '///')]):
            axis.bar([i + (index-.5)*.32 for i in range(len(ORDER))],
                     [metric(DATA[k]['scenarios'][scenario]) for k in ORDER], width=.30,
                     color=color if not hatch else '#fffdfa', edgecolor=color, hatch=hatch, label='Model '+scenario)
        axis.axhline(threshold, color='#544d44', linestyle='--', linewidth=1.1)
        axis.text(.975, threshold, f'Limit: {threshold}' + ('%' if tick == 50 else ' mV'),
                  transform=axis.get_yaxis_transform(), va='bottom', ha='right', color='#433c35',
                  bbox={'boxstyle': 'square,pad=.12', 'facecolor': '#fffdfa', 'edgecolor': 'none'}, fontsize=9)
        axis.legend(loc='upper left', ncols=2, frameon=False, handlelength=1.2, fontsize=9)
    else:
        area = [DATA[k]['area_um2'] for k in ORDER]
        feasible = [all(case['pass'] for case in DATA[key]['scenarios'].values()) for key in ORDER]
        bars = axis.bar(range(len(ORDER)), area, color='#477d74', edgecolor='#374e4b', width=.52)
        for bar, passes in zip(bars, feasible):
            if not passes:
                bar.set(facecolor='#fffdfa', edgecolor='#963b14', hatch='///')
        axis.bar_label(bars, labels=[f'{a:,.0f}' if passes else f'{a:,.0f}\nFails'
                                    for a, passes in zip(area, feasible)], padding=3, fontsize=10)
    if metric:
        values = {key: {model: metric(DATA[key]['scenarios'][model]) for model in ('A', 'B')}
                  for key in ORDER}
        provenance = {'values': values, 'limit': threshold}
    else:
        provenance = {'values': dict(zip(ORDER, area)), 'passes_both': dict(zip(ORDER, feasible))}
    target = ROOT / 'figures' / (filename + '.svg')
    fig.savefig(target, metadata={'Date': None, 'Title': ylabel, 'Description': json.dumps(provenance, sort_keys=True)})
    # Strip the SVG backend's trailing spaces while retaining path command line breaks.
    target.write_text('\n'.join(line.rstrip() for line in target.read_text().splitlines()) + '\n')
    plt.close(fig)
