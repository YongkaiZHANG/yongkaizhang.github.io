"""Versioned synthetic floorplans, routes, transformed terminals and load cases."""

from dataclasses import dataclass, replace
from fractions import Fraction

from research003.tiles import Box as TileBox
from research003.tiles import Grid, Instance, Pin, Transform
from research004.catalog import Box, Metal, TechnologyProfile


PROFILE = TechnologyProfile.load("explicit-caps-v1")
DIRECTIONS = {"M1": "horizontal", "M2": "vertical"}
NOMINAL_RAILS = (("core.VDD", Fraction(1)), ("core.VSS", Fraction(0)),
                 ("io.VDD", Fraction(".8")), ("io.VSS", Fraction(0)))
VIA_OHMS = Fraction("0.8")
VIA_AMP = Fraction("0.0012")
DERATING = Fraction("0.95")
UM = PROFILE.dbu_nm / 1000


@dataclass(frozen=True)
class Strip:
    name: str
    net: str
    layer: str
    track: int
    start: int
    stop: int

    def metal(self, width):
        low, high = self.track - width // 2, self.track + width // 2
        coords = (self.start, low, self.stop, high)
        if self.layer == "M2":
            coords = (low, self.start, high, self.stop)
        return Metal(self.net, self.layer, Box(*coords))


@dataclass(frozen=True)
class CurrentLoad:
    ip: str
    domain: str
    positive: str
    negative: str
    minimum_v: Fraction


@dataclass(frozen=True)
class Fixture:
    name: str
    split: str
    grid: Grid
    ips: tuple[Instance, ...]
    sources: tuple[tuple[Pin, Fraction], ...]
    loads: tuple[CurrentLoad, ...]
    scenarios_ua: tuple[tuple[str, tuple[int, ...]], ...]
    mandatory: tuple[Strip, ...]
    alternatives: tuple[tuple[Strip, ...], ...]
    obstacles: tuple[Metal, ...]
    nominal_rails_v: tuple[tuple[str, Fraction], ...]
    area_cap: int | None = None

    @property
    def boundary(self):
        return Box(**vars(self.grid.die))

    @property
    def allocations(self):
        return self.grid.allocate(self.ips)

    @property
    def pins(self):
        return (*[p for p, _ in self.sources], *(p for a in self.allocations for p in a.pins))

    @property
    def strips(self):
        return (*self.mandatory, *(s for option in self.alternatives for s in option))


def track(value):
    return value // 24 * 24 + 12


def pin(name, net, layer, x, y):
    return Pin(name, net, layer, TileBox(x-2, y-2, x+2, y+2))


def make_fixture(name, split, dimensions, macros, loads, *, blockage=True):
    size_x, size_y = (n * 3552 for n in dimensions)
    grid = Grid(TileBox(0, 0, size_x, size_y), str(UM), PROFILE.grid, (0, 0))
    rails = {"core.VDD": track(900), "core.VSS": track(1900),
             "io.VDD": track(size_y - 2600), "io.VSS": track(size_y - 1500)}
    strips = [Strip(net, net, "M1", y, 80, size_x-80) for net, y in rails.items()]
    sources = []
    nominals = dict(NOMINAL_RAILS)
    for net, y in rails.items():
        voltage = nominals[net]
        # Asymmetric return has one feed. Core supply has two feed points.
        xs = (128, size_x-128) if net == "core.VDD" else ((size_x-128,) if net == "io.VSS" else (128,))
        for i, x in enumerate(xs):
            sources.append((pin(f"{net}.source{i}", net, "M1", x, y), voltage))

    instances, ports = [], []
    for ip, domain, i, j, width, height, shift, minimum in macros:
        ox, oy = i*3552 + 160, j*3552 + 240
        supply, ret = domain + ".VDD", domain + ".VSS"
        coords = [(track(ox+180+shift), oy+height//3), (track(ox+width-180-shift), oy+2*height//3)]
        actual = [pin(f"{ip}.{'P' if k==0 else 'N'}", net, "M2", x, y)
                  for k, (net,(x,y)) in enumerate(zip((supply,ret),coords,strict=True))]
        master = tuple(Pin(p.name,p.net,p.layer,TileBox(p.box.x0-ox,p.box.y0-oy,p.box.x1-ox,p.box.y1-oy))
                       for p in actual)
        instances.append(Instance(ip, TileBox(0,0,width,height),master,Transform("R0",ox,oy),halo=48))
        ports.append(CurrentLoad(ip,domain,actual[0].name,actual[1].name,Fraction(minimum)))
        for p,(x,y) in zip(actual,coords,strict=True):
            low,high=sorted((y,rails[p.net]))
            strips.append(Strip(p.name,p.net,"M2",x,low-32,high+32))

    def ring(net, y, side):
        # A horizontal return arm and two vertical legs close a ring with the trunk.
        x1,x2=track(360+side*144),track(size_x-410-side*144)
        return (Strip(net+".loop",net,"M1",y,x1-32,x2+32),
                *(Strip(net+f".leg{j}",net,"M2",x,min(y,rails[net])-32,max(y,rails[net])+32)
                  for j,x in enumerate((x1,x2))))

    alternatives = (ring("core.VSS",track(2850),1), ring("core.VDD",track(500),0),
                    ring("io.VDD",track(size_y-3170),0), ring("io.VSS",track(size_y-790),1))
    obstacles = ()
    if blockage:
        # A conservative top metal mask over the optional I/O ring. Pin-access
        # spurs and declared upper-layer routes remain independently allowed.
        y = track(size_y-3170)
        obstacles = (Metal("keepout","M1",Box(size_x//2-88,y-70,size_x//2+88,y+70)),)
    result = Fixture(name,split,grid,tuple(instances),tuple(sources),tuple(ports),
                     tuple(loads),tuple(strips),alternatives,obstacles,NOMINAL_RAILS)
    validate(result)
    return result


def validate(fixture):
    pins = fixture.pins
    by_name = {pin.name: pin for pin in pins}
    if len(by_name)!=len(pins):
        raise ValueError("Duplicate physical terminal")
    nominals = dict(fixture.nominal_rails_v)
    if (len(nominals) != len(fixture.nominal_rails_v)
            or set(nominals) != {pin.net for pin in pins}
            or set(nominals) != {pin.net for pin, _ in fixture.sources}
            or any(voltage != nominals[pin.net] for pin, voltage in fixture.sources)):
        raise ValueError("Nominal rails must cover every terminal and match ideal fixture sources")
    if len({s.name for s in fixture.strips}) != len(fixture.strips):
        raise ValueError("Duplicate routing resource")
    if (not fixture.scenarios_ua or len({name for name,_ in fixture.scenarios_ua}) != len(fixture.scenarios_ua)
            or any(len(row)!=len(fixture.loads) or any(type(i) is not int or i<0 for i in row)
                   for _,row in fixture.scenarios_ua)):
        raise ValueError("Complete, nonnegative integer-µA workload columns are required")
    if any(by_name[l.positive].net != l.domain+".VDD" or by_name[l.negative].net != l.domain+".VSS"
           or not 0 < l.minimum_v < 1 for l in fixture.loads):
        raise ValueError("Invalid IP transfer or differential voltage requirement")
    if any(any(type(x) is not int or x % PROFILE.grid for x in (s.track,s.start,s.stop)) or s.start>=s.stop
           or s.track % PROFILE.rule(s.layer,"track_pitch_dbu") != PROFILE.rule(s.layer,"track_phase_dbu")
           for s in fixture.strips):
        raise ValueError("Route off the technology track lattice")


def fixtures():
    dev = make_fixture("shared-trunks","development",(4,3),(
        ("sensor","core",1,0,1800,2320,8,".942"),("filter","core",2,1,2180,1200,22,".912"),
        ("bridge","io",0,2,1300,1400,4,".744"),("serial","io",3,2,2200,1440,16,".739"),
    ), (("near-hot",(700,120,240,450)),("far-hot",(220,780,360,240)),("simultaneous",(510,590,340,500))))
    hold = make_fixture("offset-macros","held-out",(6,5),(
        ("front","core",1,0,1300,1980,12,".934"),("dsp","core",4,1,2190,1120,64,".899"),
        ("memory","core",2,2,2410,1200,36,".889"),("monitor","core",5,0,1640,2020,28,".901"),
        ("adc","io",0,4,1620,1170,41,".731"),("serializer","io",5,4,2200,1780,47,".724"),
        ("control","io",3,3,1210,1330,78,".728"),
    ), (("front-load",(460,180,200,130,210,270,120)),("remote-load",(110,580,420,290,200,420,90)),
        ("simultaneous",(310,410,330,210,310,335,210))))
    min_area = sum(s.metal(min(PROFILE.widths(s.layer))).box.area for s in dev.mandatory)
    resource = replace(dev,name="area-limited",split="stress",area_cap=min_area-1)
    via_stress = replace(dev,name="via-limited",split="stress",
                         scenarios_ua=(("via-stress",(1300,120,240,450)), *dev.scenarios_ua[1:]))
    return dev,hold,resource,via_stress
