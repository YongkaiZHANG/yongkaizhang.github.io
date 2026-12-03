"""Generate the original synthetic engineering diagrams using the Python standard library."""
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'assets' / 'diagrams'
INK, MUTED, COPPER, TEAL = '#2c251e', '#66564a', '#9d432b', '#28645c'
PAPER, GRID, BLOCK = '#fffdfa', '#e3d8cb', '#f4e3d6'


def label(x, y, value, *, size=17, color=INK, align='start', weight=500):
    return f'<text x="{x}" y="{y}" text-anchor="{align}" font-size="{size}" fill="{color}" font-weight="{weight}">{escape(value)}</text>'


def line(path, color=INK, width=2, arrow=False):
    marker = ' marker-end="url(#arrow)"' if arrow else ''
    return f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{marker}/>'


def box(x, y, w, h, fill=PAPER, stroke=GRID, dash=False):
    pattern = ' stroke-dasharray="6 4"' if dash else ''
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{fill}" stroke="{stroke}"{pattern}/>'


def dot(x, y, fill=TEAL, r=5):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"/>'


def save(name, title, description, elements):
    markup = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 320" role="img" aria-labelledby="title description">',
        f'<title id="title">{escape(title)}</title>',
        f'<desc id="description">{escape(description)}</desc>',
        '<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0L7 3.5 0 7Z" fill="#2c251e"/></marker>',
        '<pattern id="keepout" width="8" height="8" patternUnits="userSpaceOnUse"><path d="M0 8L8 0" stroke="#b37b64" stroke-width="1"/></pattern></defs>',
        f'<rect width="640" height="320" rx="14" fill="{PAPER}"/>',
        '<g font-family="system-ui,sans-serif">',
        *elements, '</g>', '</svg>',
    ]
    (OUT / f'{name}.svg').write_text('\n'.join(markup) + '\n', encoding='utf-8')


def hybrid_bond():
    parts = [label(28, 37, 'Normalize each die', size=21, weight=700),
             label(345, 37, 'Search a local neighborhood', size=21, weight=700)]
    for x, y, text, color in [(38, 68, 'Die A', TEAL), (172, 115, 'Die B', COPPER)]:
        parts += [box(x, y, 105, 107, PAPER, color), label(x + 13, y + 24, text, color=color)]
        parts += [dot(x+22+i*29, y+45+j*23, color) for i in range(3) for j in range(3)]
    parts += [line('M178 235L113 198', arrow=True), label(41, 254, 'p′ = Rp + t', size=21), line('M298 155H331', arrow=True)]
    parts += [box(355, 65, 230, 178)]
    for x in [401, 447, 493, 539]:
        parts.append(line(f'M{x} 67V241', GRID, 1))
    for y in [109,153,197]:
        parts.append(line(f'M357 {y}H583', GRID, 1))
    parts += [box(425,107,94,94,'none',COPPER,True),
              '<circle cx="472" cy="154" r="47" fill="none" stroke="#28645c" stroke-width="2"/>',
              dot(472,154,INK,6), dot(445,173), dot(501,154), dot(509,115,COPPER,5), dot(543,178,MUTED,4),
              label(350,274,'Dashed square: lookup window',size=15),
              label(350,297,'Circle: exact distance test',size=15,color=TEAL),
              label(41,290,'Use common units and origin',size=15,color=MUTED)]
    save('hybrid-bond', 'Hybrid-bond pad transform and candidate search',
         'Two die-local frames map into a shared frame. A square grid lookup finds candidates and the exact circular predicate rejects a corner candidate.', parts)


def smart_buffer():
    parts = [label(27,35,'Before · ordered source-to-sink bus',size=21,weight=700),
             label(27,152,'After · buffers at legal sites',size=21,weight=700),
             box(224,166,192,109,'url(#keepout)',COPPER,True),
             label(320,270,'S2–S3 keepout',align='middle',color=COPPER),
             label(28,305,'Illustrative wiring and pin access',size=15,color=MUTED)]
    for bit, x in enumerate([106,174,466,534]):
        y=56+bit*19
        parts += [label(29,y+5,f'b{bit}',size=14),line(f'M61 {y}H576',width=1.5,arrow=True)]
        y=182+bit*20
        parts += [label(29,y+5,f'b{bit}',size=14),line(f'M61 {y}H{x-15}'),
                  line(f'M{x+13} {y}H576',width=2,arrow=True),
                  f'<path d="M{x-13} {y-8}v16l20-8Z" fill="{TEAL}"/>',
                  dot(x-16,y,TEAL,3),dot(x+12,y,TEAL,3),
                  label(x,281,f'S{[0,1,4,5][bit]}',size=15,align='middle')]
    save('smart-buffer','Ordered bus before and after buffer placement',
         'Four bus bits retain source-to-sink order through legal sites S0, S1, S4 and S5. Sites S2 and S3 prohibit buffer placement but are not a routing blockage in this schematic.',parts)


def pin_placement():
    parts=[label(27,40,'Legal slots along a synthetic die edge',size=21,weight=700),
           box(34,84,572,86,'#e8efeb',TEAL),
           box(261,89,116,76,'url(#keepout)',COPPER,True),
           line('M42 143H596',MUTED),
           label(320,111,'Reserved',size=15,color=COPPER,align='middle')]
    for index in range(10):
        x=60+57*index
        parts.append(label(x,192,str(index),size=15,align='middle'))
        if index in (4,5):
            parts.append(label(x,150,'×',size=19,align='middle',color=COPPER,weight=700))
        else:
            parts.extend([line(f'M{x} 130v22',TEAL),dot(x,143,INK if index==0 else TEAL)])
    parts += [label(60,224,'Fixed',size=15,align='middle'),label(173,224,'3 slots',align='middle'),
              line('M114 202H231',TEAL),label(488,224,'4 slots',align='middle'),line('M401 202H573',TEAL),
              label(34,279,'Five-pin group',weight=700),line('M170 273H214',arrow=True),
              label(227,279,'Unplaced · longest legal run is 4',color=COPPER)]
    save('pin-placement','Legal slots and unplaced pin group',
         'Slot zero is fixed, slots four and five are blocked, and two contiguous legal runs have capacities three and four. A five-pin ordered group cannot fit.',parts)


def release():
    parts=[label(28,38,'A traceable release run',size=21,weight=700)]
    for x,y,w,h,top,bottom in [(25,126,133,67,'Manifest','Inputs + rules'),(193,126,123,67,'Stream-out','Artifact + status'),
                               (351,77,104,61,'DRC','Job + log'),(351,182,104,61,'LVS','Job + log'),
                               (493,126,121,67,'Report','Evidence links')]:
        parts += [box(x,y,w,h,'#e8efeb',TEAL),
                  label(x+w/2,y+26,top,align='middle',weight=700),label(x+w/2,y+47,bottom,align='middle',size=13)]
    parts += [line('M159 159H189',arrow=True),line('M317 159H333V107H347',arrow=True),
              line('M333 159V212H347',arrow=True),line('M456 107H474V159H489',arrow=True),line('M456 212H474V159'),
              label(26,276,'Export fails → mark DRC and LVS skipped',color=COPPER,weight=700),
              label(26,299,'Persist the outcome and associated output paths',size=15,color=MUTED)]
    save('release-automation','Release job and evidence flow',
         'A manifest feeds stream-out, which enables DRC and LVS on success. A report links their evidence. Failed stream-out records both downstream checks as skipped.',parts)


def corner_stitching():
    parts=[label(24,38,'Tile neighbors',size=21,weight=700),label(346,38,'Spacing check after an edit',size=21,weight=700)]
    for x,y,w,h,fill,name in [(27,70,260,55,PAPER,'Empty'),(27,125,62,81,PAPER,'Empty'),(89,125,113,81,'#dbece6','Solid'),
                               (202,125,85,81,PAPER,'Empty'),(27,206,260,58,PAPER,'Empty')]:
        parts += [box(x,y,w,h,fill,MUTED),label(x+w/2,y+h/2+6,name,size=15,align='middle')]
    parts += [line('M191 140V105',arrow=True),line('M99 192V223',arrow=True),
              line('M190 138H218',arrow=True),line('M102 192H77',arrow=True),
              box(355,91,130,124,'#f8eee5',COPPER,True),box(385,121,53,53,'#dbece6',TEAL),
              box(402,132,53,53,'none',TEAL,True),box(468,173,51,48,'#dbece6',TEAL),box(552,215,48,38,'#dbece6',TEAL),
              label(358,109,'Dirty region',color=COPPER,size=15),
              label(28,296,'Illustrative corner links',size=15,color=MUTED),
              label(346,268,'Old ∪ new extent, expanded by',size=15),
              label(346,292,'the spacing search margin',size=15)]
    save('corner-stitching','Corner-linked tiles and spacing dirty region',
         'The occupied tile links to empty neighbors. A separate spacing diagram encloses old and new rectangle extents plus margin and includes a nearby shape.', parts)


def analog():
    parts=[label(26,38,'Direction-aware routing',size=21,weight=700),
           label(343,38,'Common-centroid pair',size=21,weight=700)]
    for x in range(36,290,39):
        parts.append(line(f'M{x} 70V267',GRID,1))
    for y in range(72,269,39):
        parts.append(line(f'M36 {y}H271',GRID,1))
    parts += [box(112,111,81,116,'url(#keepout)',COPPER,True),
              line('M36 228H75V72H270V189',TEAL,5,True),dot(36,228),dot(270,189,COPPER),
              label(26,296,'State includes incoming direction',size=15,color=MUTED)]
    for x,y,text in [(362,81,'A'),(466,81,'B'),(362,165,'B'),(466,165,'A')]:
        parts += [box(x,y,104,84,'#e0efe9' if text=='A' else BLOCK,TEAL if text=='A' else COPPER),
                  label(x+52,y+50,text,align='middle',weight=700)]
    parts += [line('M406 165H525M466 105V226',MUTED,1),dot(466,165,INK,5),
              label(344,296,'Shared centroid for equal unit weights',size=15,color=MUTED)]
    save('analog-layout','Directional routing and common-centroid placement',
         'A routed path goes around a blocked rectangle. The A B by B A arrangement has coincident equal-weight centroids.',parts)


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    for draw in (hybrid_bond, smart_buffer, pin_placement, release, corner_stitching, analog):
        draw()
