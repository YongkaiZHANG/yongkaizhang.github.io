"""Exact DBU allocation and geometry/interface preflight for synthetic layouts."""

from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    def __post_init__(self):
        if any(type(x) is not int for x in vars(self).values()) or self.x0 >= self.x1 or self.y0 >= self.y1:
            raise ValueError('Expected positive-area integer DBU rectangle')

    @property
    def area(self):
        return (self.x1-self.x0)*(self.y1-self.y0)

    def contains(self, box):
        return self.x0 <= box.x0 < box.x1 <= self.x1 and self.y0 <= box.y0 < box.y1 <= self.y1

    def overlaps(self, box):
        return self.x0 < box.x1 and box.x0 < self.x1 and self.y0 < box.y1 and box.y0 < self.y1

    def expand(self, halo):
        return Box(self.x0-halo, self.y0-halo, self.x1+halo, self.y1+halo)


ROTATIONS = {
    'R0': (1,0,0,1), 'R90': (0,-1,1,0), 'R180': (-1,0,0,-1), 'R270': (0,1,-1,0),
    'MX': (1,0,0,-1), 'MY': (-1,0,0,1), 'MXR90': (0,1,1,0), 'MYR90': (0,-1,-1,0),
}


@dataclass(frozen=True)
class Transform:
    orientation: str
    dx: int
    dy: int

    def box(self, box):
        a,b,c,d = ROTATIONS[self.orientation]
        points = [(a*x+b*y+self.dx,c*x+d*y+self.dy)
                  for x in (box.x0,box.x1) for y in (box.y0,box.y1)]
        x,y = zip(*points)
        return Box(min(x),min(y),max(x),max(y))


@dataclass(frozen=True)
class Pin:
    name: str
    net: str
    layer: str
    box: Box


@dataclass(frozen=True)
class Instance:
    name: str
    footprint: Box
    pins: tuple[Pin,...]
    transform: Transform
    halo: int = 0


@dataclass(frozen=True)
class Allocation:
    instance: str
    actual: Box
    keepout: Box
    reserved: Box
    pins: tuple[Pin,...]
    tile_range: tuple[int,int,int,int]

    @property
    def tile_count(self):
        i,j,I,J = self.tile_range
        return (I-i)*(J-j)


@dataclass(frozen=True)
class Grid:
    die: Box
    dbu_um: str
    manufacturing_step: int
    origin: tuple[int,int]
    pitch_um: str = '8.88'

    def __post_init__(self):
        if Fraction(self.dbu_um) <= 0 or Fraction(self.pitch_um) <= 0 or self.manufacturing_step <= 0:
            raise ValueError('DBU, pitch and manufacturing step must be positive')
        if type(self.manufacturing_step) is not int or len(self.origin) != 2 or any(
                type(x) is not int or x % self.manufacturing_step for x in self.origin):
            raise ValueError('Origin is off the manufacturing grid')
        if self.pitch % self.manufacturing_step:
            raise ValueError('Tile pitch is incompatible with the manufacturing grid')

    @property
    def pitch(self):
        ticks = Fraction(self.pitch_um)/Fraction(self.dbu_um)
        if ticks.denominator != 1:
            raise ValueError('Tile pitch is not exactly representable in DBU')
        return ticks.numerator

    def index(self,x,y):
        ox,oy = self.origin
        return (x-ox)//self.pitch,(y-oy)//self.pitch

    def span(self,box):
        i,j = self.index(box.x0,box.y0)
        I,J = self.index(box.x1-1,box.y1-1)
        return i,j,I+1,J+1

    def region(self,span):
        i,j,I,J = span
        x,y = self.origin
        p = self.pitch
        return Box(x+i*p,y+j*p,x+I*p,y+J*p)

    def fixed(self, instance):
        """Reserve tiles around actual transformed geometry, without changing placements."""
        if type(instance.halo) is not int or instance.halo < 0:
            raise ValueError('Halo must be nonnegative integer DBU')
        actual = instance.transform.box(instance.footprint)
        keepout = actual.expand(instance.halo)
        if not self.die.contains(keepout):
            raise ValueError(f'{instance.name} footprint or halo is off-die')
        span = self.span(keepout)
        pins = tuple(Pin(p.name,p.net,p.layer,instance.transform.box(p.box)) for p in instance.pins)
        for box in (actual, keepout, *(p.box for p in pins)):
            if any(x % self.manufacturing_step for x in vars(box).values()):
                raise ValueError('Transformed geometry is off the manufacturing grid')
        if len({p.name for p in pins}) != len(pins) or any(not actual.contains(p.box) for p in pins):
            raise ValueError('Ambiguous pin ID or power pin outside actual footprint')
        return Allocation(instance.name,actual,keepout,self.region(span),pins,span)

    def movable(self,instance,tile):
        """Derive a legal transform for a new instance anchored to an approved tile."""
        from dataclasses import replace
        i,j = tile
        x,y = self.origin
        base = Transform(instance.transform.orientation,0,0).box(instance.footprint).expand(instance.halo)
        dx,dy = x+i*self.pitch-base.x0, y+j*self.pitch-base.y0
        return self.fixed(replace(instance,transform=Transform(instance.transform.orientation,dx,dy)))

    def allocate(self,instances):
        reserved = []
        ids = set()
        for instance in instances:
            if instance.name in ids:
                raise ValueError('Duplicate instance ID')
            item = self.fixed(instance)
            if any(item.reserved.overlaps(old.reserved) for old in reserved):
                raise ValueError(f'Quantized placement conflict at {instance.name}')
            reserved.append(item)
            ids.add(instance.name)
        return tuple(reserved)

    def legal_tile(self,tile):
        i,j = tile
        mask = self.region((i,j,i+1,j+1))
        if not mask.overlaps(self.die):
            raise ValueError('Tile is outside the die')
        return Box(max(mask.x0,self.die.x0),max(mask.y0,self.die.y0),
                   min(mask.x1,self.die.x1),min(mask.y1,self.die.y1))


@dataclass(frozen=True, order=True)
class Terminal:
    coordinate: int
    layer: str
    net: str
    width: int


@dataclass(frozen=True)
class Template:
    """Boundary signature per side, separate from ownership and reduced circuits."""
    west: tuple[Terminal,...] = ()
    east: tuple[Terminal,...] = ()
    south: tuple[Terminal,...] = ()
    north: tuple[Terminal,...] = ()


def verify_templates(grid,templates,allowed_layers,deny=()):
    """Check declared seam compatibility and local blockage intersections.

    This preflight does not extract layout polygons or perform full physical DRC.
    """
    for (i,j),template in templates.items():
        tile = grid.legal_tile((i,j))
        raw = grid.region((i,j,i+1,j+1))
        for side,neighbor,opposite in (('west',(i-1,j),'east'),('east',(i+1,j),'west'),
                                       ('south',(i,j-1),'north'),('north',(i,j+1),'south')):
            terminals = sorted(getattr(template,side))
            vertical = side in ('west','east')
            fixed = getattr(raw,{'west':'x0','east':'x1','south':'y0','north':'y1'}[side])
            lo,hi = (tile.y0,tile.y1) if vertical else (tile.x0,tile.x1)
            for k,port in enumerate(terminals):
                if (port.layer not in allowed_layers or not port.net or port.width <= 0 or
                    2*port.coordinate-port.width < 2*lo or 2*port.coordinate+port.width > 2*hi):
                    raise ValueError('Illegal terminal cross-section')
                earlier = terminals[:k]
                if any(old.layer==port.layer and
                       2*abs(old.coordinate-port.coordinate)<old.width+port.width for old in earlier):
                    raise ValueError('Overlapping terminal cross-sections')
                for layer,box in deny:
                    along0,along1 = (box.y0,box.y1) if vertical else (box.x0,box.x1)
                    across0,across1 = (box.x0,box.x1) if vertical else (box.y0,box.y1)
                    if (layer==port.layer and across0<=fixed<=across1 and
                        2*along0<2*port.coordinate+port.width and 2*along1>2*port.coordinate-port.width):
                        raise ValueError('Port intersects a layer blockage')
            other = templates.get(neighbor)
            if terminals != (sorted(getattr(other,opposite)) if other else []):
                raise ValueError('Incompatible tile seam')
