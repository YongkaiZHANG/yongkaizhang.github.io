"""Insert publication tables computed from recorded Research 002 JSON."""

from html import escape
from pathlib import Path
import json
import re

ROOT = Path(__file__).parent
ARTICLE = ROOT.parent/'research-002.html'


def table(caption, headings, rows):
    header = ''.join(f'<th scope="col">{escape(item)}</th>' for item in headings)
    body = '\n'.join('              <tr><th scope="row">'+escape(str(row[0]))+'</th>'+
                     ''.join(f'<td>{escape(str(item))}</td>' for item in row[1:])+'</tr>' for row in rows)
    return (f'<div class="results-table-region" role="region" aria-label="{escape(caption)}" tabindex="0">\n'
            f'            <table class="results-table"><caption>{escape(caption)}</caption>\n'
            f'              <thead><tr>{header}</tr></thead>\n              <tbody>\n{body}\n'
            '              </tbody>\n            </table>\n          </div>')


def compute():
    data = json.loads((ROOT/'results.json').read_text())
    first,held,medium,scale = data['cases']
    timings = [c['scaling'] for c in data['cases']]+[data['higher_port_count']]
    verification = [
        ('Maximum full vs recovered voltage error',f'{max(r["maximum_voltage_error_V_per_affine_column"] for r in timings):.3g} V'),
        ('Maximum full vs recovered current error',f'{max(r["maximum_current_error_A_per_affine_column"] for r in timings):.3g} A'),
        ('Maximum ngspice voltage error',f'{max(r["voltage_V"] for r in first["ngspice"]):.3g} V'),
        ('Maximum ngspice signed current error',f'{max(r["signed_branch_current_A"] for r in first["ngspice"]):.3g} A'),
        ('Maximum uniform scaled KCL',f'{max(c["uniform_residual"]["scaled_kcl"] for c in data["cases"]):.3g}'),
        ('LP checks / maximum discrepancy',f'{sum(c["lp"]["checked_rows"] for c in data["cases"])} rows / {max(c["lp"]["maximum_normalized_error"] for c in data["cases"]):.3g} normalized'),
        ('Certified one-block contraction',f'{first["compression"]["certified_omissions"]} omitted / {first["compression"]["kept_rows"]} retained'),
    ]
    methods = [('Uniform','uniform'),('Current-driven sizing','current'),('Hotspot sizing','hotspot'),
               ('Adjoint sizing','adjoint'),('64 more sizing probes','extra_sizing_control'),
               ('64 topology probes','topology')]
    feasible_cost = lambda case,k:f'{case[k]["cost_equivalent_um2"]:,.2f}' if case[k]['feasible'] else 'Unresolved'
    search = [(name,feasible_cost(first,k),feasible_cost(held,k),
               f'{medium[k]["maximum_normalized_violation"]:.3f}') for name,k in methods]
    search_text = table('Matched electrical and geometry checks',('Method','8×8 seed 7 cost',
                         '8×8 seed 19 cost','16×16 maximum violation'),search)
    base = first['tiny_enumeration']
    for case in (first,held):
        topo,control = case['topology'],case['extra_sizing_control']
        assert topo['feasible'] and control['feasible']
    gains = [100*(1-c['topology']['cost_equivalent_um2']/c['extra_sizing_control']['cost_equivalent_um2']) for c in (first,held)]
    search_text += (f'<p>Costs for the 8×8 cases are in equivalent µm². Positive 16×16 values denote '
                    f'constraint exceedance, so no cost is ranked. The topology continuation reduced '
                    f'cost by {gains[0]:.2f}% and {gains[1]:.2f}% versus the same-budget sizing continuation.'
                    f' The 32×32 uniform sweep had {scale["uniform"]["feasible_candidates"]} feasible settings '
                    f'of {scale["uniform"]["candidates"]}. The five-edge exhaustive slice had '
                    f'{base["feasible_count"]} feasible settings of {base["candidates"]} and its minimum was '
                    f'{base["best"]["cost_equivalent_um2"]:,.2f} equivalent µm².</p>')
    example = data['exemplar']
    before,after = example['before'],example['after']
    wire_catalog = sum(edge['layer'] != 'V12' for edge in before['edges'])
    coverage = [sum(edge['layer'] != 'V12' and level > 0
                    for edge,level in zip(state['edges'],state['levels']))/wire_catalog
                for state in (before,after)]
    u,t = first['uniform'],first['topology']
    search_text += (f'<p>On seed 7, occupied wire length went from {coverage[0]*100:.1f}% to '
                    f'{coverage[1]*100:.1f}% of the legal centerline catalog. Across workloads, '
                    f'minimum hidden differential moved from {u["minimum_internal_differential_V"]:.6f} V '
                    f'to {t["minimum_internal_differential_V"]:.6f} V, while maximum external utilization '
                    f'moved from {100*u["maximum_external_utilization"]:.1f}% to '
                    f'{100*t["maximum_external_utilization"]:.1f}%. The seed 19 topology result clears its '
                    f'internal voltage floor by only {(held["topology"]["minimum_internal_differential_V"]-.955)*1e6:.2f} µV.</p>')
    timing_names = ['8×8 seed 7','8×8 seed 19','16×16, 4 ports','32×32, 4 ports','16×16, 12 ports']
    rows = []
    for name,r in zip(timing_names,timings):
        flat,cached = r['allocation']['flat'],r['allocation']['cached_contract']
        rows.append((name,f'{r["measured_total_ms"]["flat"]:.2f}',f'{r["measured_total_ms"]["cached_contract"]:.2f}',
                     f'{r["measured_total_ms"]["fresh_contract"]:.2f}',f'{flat["factor_nnz"]:,} / {cached["factor_nnz"]:,}'))
    return {'verification':table('Numerical checks from the recorded run',('Check','Observed result'),verification),
            'search':search_text,'timing':table('Median totals over three 25-map runs (ms)',('Fixture','Flat',
                                                'Cached + preparation','Recompiled','LU nnz flat / cached'),rows)}


if __name__ == '__main__':
    text = ARTICLE.read_text()
    for key,body in compute().items():
        marker = f'<!-- results:{key} -->'
        end = f'<!-- end:{key} -->'
        if end in text:
            pattern = re.escape(marker)+'.*?'+re.escape(end)
        else:
            pattern = re.escape(marker)
        text,count = re.subn(pattern,lambda _:marker+'\n          '+body+'\n          '+end,text,flags=re.S)
        if count != 1:
            raise ValueError(f'Expected one result marker for {key}')
    ARTICLE.write_text(text)
