"""On-demand directional strip geometry and independent GDS readback rules."""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations, product

import klayout.db as kdb

from research004.catalog import Box, Metal, ViaArray, pair_error, peak_density
from research004.klayout_check import export_gds, read_rectangles

from .fixture import PROFILE


@dataclass(frozen=True)
class Physical:
    metals: tuple[Metal, ...]
    vias: tuple[ViaArray, ...]
    area: int


def centerline(metal):
    b = metal.box
    if metal.layer == "M1":
        return (b.y0+b.y1)//2, b.x0, b.x1
    return (b.x0+b.x1)//2, b.y0, b.y1


def directional(metal):
    b = metal.box
    return metal if metal.layer == "M1" else Metal(metal.net,metal.layer,Box(b.y0,b.x0,b.y1,b.x1))


def legal_metal(fixture, pieces):
    boundary = fixture.boundary
    for p in pieces:
        oriented = directional(p)
        if (PROFILE.width_errors(p.layer,oriented.box.width)
                or oriented.box.area < PROFILE.rule(p.layer,"min_area_dbu2")
                or not boundary.contains(p.box)):
            raise ValueError(f"Metal width, area or boundary violation on {p.layer}")
        for obstacle in fixture.obstacles:
            if p.layer == obstacle.layer and pair_error(PROFILE,oriented,directional(obstacle)):
                raise ValueError(f"Routing blockage on {p.layer}")
    for a,b in combinations(pieces,2):
        if a.layer == b.layer and pair_error(PROFILE,directional(a),directional(b)):
            raise ValueError(f"Route spacing or short on {a.layer}")
    rule = PROFILE.rule("M1","density")
    density=peak_density([p.box for p in pieces if p.layer=="M1"],boundary,*rule["window_dbu"])
    if density>Fraction(rule["max_fraction"]):
        raise ValueError("Sliding-window density exceeds synthetic M1 limit")


def layout(fixture, widths):
    if len(widths)!=len(fixture.strips):
        raise ValueError("Design must bind the common routing resources")
    if any(w not in PROFILE.widths(s.layer) for s,w in zip(fixture.mandatory,widths) ):
        raise ValueError("Mandatory route is absent or has an invalid width")
    offset=len(fixture.mandatory)
    for option in fixture.alternatives:
        selected=widths[offset:offset+len(option)]
        if any(selected) and not all(selected):
            raise ValueError("A ring option must be enabled as a whole")
        offset+=len(option)
    for s,w in zip(fixture.strips,widths,strict=True):
        if w and w not in PROFILE.widths(s.layer):
            raise ValueError("Width is outside the technology catalog")
    pieces=tuple(s.metal(w) for s,w in zip(fixture.strips,widths,strict=True) if w)
    legal_metal(fixture,pieces)
    area=sum(m.box.area for m in pieces)
    if fixture.area_cap is not None and area > fixture.area_cap:
        raise ValueError("Metal resource budget exceeded")
    cuts=[]
    size=PROFILE.via("V1","cut_size_dbu")
    spacing=PROFILE.via("V1","cut_spacing_dbu")
    lower,upper=PROFILE.via("V1","enclosure_dbu")
    for h,v in product((m for m in pieces if m.layer=="M1"),(m for m in pieces if m.layer=="M2")):
        if h.net!=v.net:
            continue
        y,x0,x1=centerline(h)
        x,y0,y1=centerline(v)
        if x0 < x < x1 and y0 < y < y1:
            cut=ViaArray(h.net,"V1",x-size//2,y-size//2,1,1)
            box,=cut.cuts(PROFILE)
            if not (h.box.contains(box,x_margin=lower) and v.box.contains(box,y_margin=upper)):
                raise ValueError("Via landing enclosure violation")
            if any(max(box.gaps(old.cuts(PROFILE)[0]))<spacing for old in cuts):
                raise ValueError("Via cut spacing violation")
            cuts.append(cut)
    return Physical(pieces,tuple(cuts),area)


def split_at_seams(fixture, metals):
    for metal in metals:
        b=metal.box
        x=metal.layer=="M1"
        a,z=(b.x0,b.x1) if x else (b.y0,b.y1)
        pitch=fixture.grid.pitch
        bounds=[a,*range((a//pitch+1)*pitch,z,pitch),z]
        for lo,hi in zip(bounds,bounds[1:]):
            yield Metal(metal.net,metal.layer,Box(lo,b.y0,hi,b.y1) if x else Box(b.x0,lo,b.x1,hi))


def _box_values(box):
    return box.x0, box.y0, box.x1, box.y1


def _gds_values(box):
    return box.left, box.bottom, box.right, box.top


def save(path,fixture,physical):
    # The existing exporter allocates nonconductive annotation datatypes for
    # obstacle groups. Use that allocation for terminal markers as well and
    # retain their distinct roles and names in the returned manifest.
    markers = {f"@terminal:{pin.name}": pin for pin in fixture.pins}
    if any(obstacle.net in markers for obstacle in fixture.obstacles):
        raise ValueError("Blockage name collides with reserved terminal marker")
    annotations = (*fixture.obstacles, *(Metal(key, pin.layer, Box(*_box_values(pin.box)))
                                        for key, pin in markers.items()))
    manifest = export_gds(path, PROFILE, fixture.boundary, tuple(split_at_seams(fixture,physical.metals)),
                          physical.vias, annotations)
    return [dict(entry, type="terminal", name=markers[entry["net"]].name, net=markers[entry["net"]].net)
            if entry["type"]=="obstacle" and entry["net"] in markers else entry for entry in manifest]


def independent_readback(path,fixture,manifest):
    """Check actual GDS, including the original fixture's die, blockages and pins."""
    transport = [dict(entry, type="obstacle", net=f"@terminal:{entry['name']}")
                 if entry["type"]=="terminal" else entry for entry in manifest]
    boundary, geometry = read_rectangles(path,transport,PROFILE)
    if _gds_values(boundary) != _box_values(fixture.boundary):
        raise ValueError("GDS die mismatch")
    declarations = {tuple(entry["gds"]): entry for entry in manifest}
    geometry = [(declarations[tuple(entry["gds"])], boxes) for entry, boxes in geometry]
    actual_obstacles = Counter((entry["layer"],entry["net"],_gds_values(box))
                               for entry, boxes in geometry if entry["type"]=="obstacle" for box in boxes)
    expected_obstacles = Counter((m.layer,m.net,_box_values(m.box)) for m in fixture.obstacles)
    if actual_obstacles != expected_obstacles:
        raise ValueError("GDS blockages do not match the original fixture")
    actual_terminals = Counter((entry["name"],entry["layer"],entry["net"],_gds_values(box))
                               for entry, boxes in geometry if entry["type"]=="terminal" for box in boxes)
    expected_terminals = Counter((pin.name,pin.layer,pin.net,_box_values(pin.box)) for pin in fixture.pins)
    if actual_terminals != expected_terminals:
        raise ValueError("GDS transformed terminals do not match the original fixture")
    regions = {layer:kdb.Region() for layer in ("M1","M2","V1")}
    metal = []
    cuts = []
    obstacles = []
    rectangles = []
    for entry,boxes in geometry:
        layer=entry["layer"]
        for b in boxes:
            if any(x%PROFILE.grid for x in (b.left,b.bottom,b.right,b.top)) or not (kdb.Region(b)-kdb.Region(boundary)).is_empty():
                raise ValueError("GDS grid or boundary mismatch")
            rectangles.append(dict(layer=layer,net=entry["net"],role=entry["type"],
                                   box=[b.left,b.bottom,b.right,b.top]))
        if entry["type"]=="metal":
            region=kdb.Region(boxes)
            regions[layer]+=region
            for poly in region.merged().each():
                if not poly.is_box():
                    raise ValueError("Unsupported GDS metal junction polygon")
                b=poly.bbox()
                w=b.height() if layer=="M1" else b.width()
                longitudinal=b.width() if layer=="M1" else b.height()
                if (w not in PROFILE.widths(layer) or longitudinal<=w
                        or b.area()<PROFILE.rule(layer,"min_area_dbu2")):
                    raise ValueError("GDS metal width, length or area violation")
                metal.append((layer,entry["net"],b))
        elif entry["type"]=="via":
            if entry["array"][1:] != [1,1] or len(boxes)!=1:
                raise ValueError("GDS subset requires individual physical cuts")
            cuts.append((entry["net"],boxes[0]))
            regions["V1"]+=kdb.Region(boxes)
        elif entry["type"]=="obstacle":
            obstacles.extend((layer,entry["net"],b) for b in boxes)

    def coordinates(layer,b):
        return (b.left,b.right,b.height()) if layer=="M1" else (b.bottom,b.top,b.width())

    for (layer,_,a),(other,_,b) in (*combinations(metal,2),*product(metal,obstacles)):
        if layer!=other:
            continue
        start,end,w=coordinates(layer,a)
        begin,stop,other_w=coordinates(layer,b)
        length=max(0,min(end,stop)-max(start,begin))
        gap=PROFILE.rule(layer,"base_spacing_dbu")
        for width_rule,run,spacing in PROFILE.rule(layer,"wide_spacing_dbu"):
            if max(w,other_w)>width_rule and length>run:
                gap=max(gap,spacing)
        if a.enlarged(gap-1).touches(b):
            raise ValueError("GDS spacing, blockage or short")
    via_space=PROFILE.via("V1","cut_spacing_dbu")
    if any(a.enlarged(via_space-1).touches(b) for (_,a),(_,b) in combinations(cuts,2)):
        raise ValueError("GDS cut spacing violation")
    size=PROFILE.via("V1","cut_size_dbu")
    for net,b in cuts:
        lower,upper=PROFILE.via("V1","enclosure_dbu")
        if b.width()!=size or b.height()!=size:
            raise ValueError("GDS cut size violation")
        for layer,mask in (("M1",kdb.Box(b.left-lower,b.bottom,b.right+lower,b.top)),
                           ("M2",kdb.Box(b.left,b.bottom-upper,b.right,b.top+upper))):
            if not any(l==layer and m==net and (kdb.Region(mask)-kdb.Region(c)).is_empty() for l,m,c in metal):
                raise ValueError("GDS via landing or net mismatch")
    density=PROFILE.rule("M1","density")
    width,height=density["window_dbu"]
    def origins(low,high,size,edges):
        return {low,high-size}|{pos for edge in edges for pos in (edge,edge-size) if low<=pos<=high-size}
    m1=[b for l,_,b in metal if l=="M1"]
    xs=origins(boundary.left,boundary.right,width,(x for b in m1 for x in (b.left,b.right)))
    ys=origins(boundary.bottom,boundary.top,height,(y for b in m1 for y in (b.bottom,b.top)))
    for x,y in product(xs,ys):
        if Fraction((regions["M1"] & kdb.Region(kdb.Box(x,y,x+width,y+height))).area(),width*height)>Fraction(density["max_fraction"]):
            raise ValueError("GDS sliding-window density violation")
    area=sum(regions[layer].area() for layer in ("M1","M2"))
    if fixture.area_cap is not None and area>fixture.area_cap:
        raise ValueError("GDS resource budget exceeded")
    pieces=tuple(Metal(net,layer,Box(b.left,b.bottom,b.right,b.top)) for layer,net,b in metal)
    arrays=tuple(ViaArray(net,"V1",b.left,b.bottom,1,1) for net,b in cuts)
    return Physical(pieces,arrays,area),regions,rectangles
