"""The board model: substrate, footprints, nets, tracks, vias, pads —
positions in mm.

Reads .kicad_pcb (KiCad 6/7/8). Footprint pads AND graphics are composed
through the footprint's placement (position + rotation), because their
coordinates are LOCAL — skipping that composition puts every pad and
every silkscreen line of a rotated footprint in the wrong place,
silently.

A board is not just copper: it is a substrate with parts on it. The
model carries the board outline (Edge.Cuts, or the copper bbox as a
fallback) and each footprint's reference, value and body outline, so a
render can look like a board instead of like loose wires.

Real boards are more than straight segments. This reader also ingests:
  * ARC tracks (KiCad 7/8 route in arcs) — tessellated into short
    sub-segments so every existing check works unchanged, with the arc
    length preserved;
  * ZONES / copper pours — the ground plane is how half a real board's
    nets actually connect, so a pad sitting on its net's pour is
    connected, not "open";
  * the STACKUP — real copper weight and dielectric, so current and
    impedance use the board's numbers instead of an assumed 1 oz.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from . import sexpr as S
from .errors import BadBoardError


@dataclass
class Track:
    start: tuple[float, float]
    end: tuple[float, float]
    width: float
    layer: str
    net: int
    arc: bool = False            # True if this segment came from an arc

    @property
    def length(self) -> float:
        return math.dist(self.start, self.end)


@dataclass
class Via:
    at: tuple[float, float]
    size: float
    drill: float
    net: int
    layers: tuple[str, str] = ("F.Cu", "B.Cu")


@dataclass
class Pad:
    ref: str                     # footprint reference, e.g. "R1"
    name: str                    # pad number/name, e.g. "1"
    at: tuple[float, float]      # WORLD position, composed
    size: tuple[float, float]
    shape: str                   # circle | rect | roundrect | oval ...
    net: int
    layers: tuple[str, ...]
    through: bool
    rot: float = 0.0             # WORLD rotation (footprint + local), deg


@dataclass
class Arc:
    """An arc track, kept as its tessellated world polyline so a render
    can draw the true curve. Its length is the polyline length, and the
    same points are emitted as Track sub-segments for the checks."""
    pts: list[tuple[float, float]]
    width: float
    layer: str
    net: int

    @property
    def length(self) -> float:
        return sum(math.dist(self.pts[i], self.pts[i + 1])
                   for i in range(len(self.pts) - 1))


@dataclass
class Zone:
    """One filled copper polygon of a pour, in world coordinates, on one
    copper layer. A zone with several islands parses to several Zones."""
    net: int
    layer: str
    polygon: list[tuple[float, float]]     # closed ring, world mm

    def bbox(self) -> tuple[float, float, float, float]:
        xs = [p[0] for p in self.polygon]
        ys = [p[1] for p in self.polygon]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class Footprint:
    ref: str                     # U1, J1, R3 ...
    value: str                   # "STM32", "100nF", "" ...
    at: tuple[float, float]      # WORLD placement
    rot: float                   # degrees
    layer: str                   # F.Cu (top) or B.Cu (bottom)
    pads: list[Pad] = field(default_factory=list)
    # body outline(s): world-space polylines from silkscreen / fab /
    # courtyard graphics, or a single rectangle inferred from the pads
    body: list[list[tuple[float, float]]] = field(default_factory=list)
    body_inferred: bool = False

    def pad_bbox(self) -> tuple[float, float, float, float]:
        xs = [p.at[0] for p in self.pads] or [self.at[0]]
        ys = [p.at[1] for p in self.pads] or [self.at[1]]
        exs = [p.size[0] / 2 for p in self.pads] or [0.5]
        return (min(x - e for x, e in zip(xs, exs)),
                min(y - e for y, e in zip(ys, exs)),
                max(x + e for x, e in zip(xs, exs)),
                max(y + e for y, e in zip(ys, exs)))


@dataclass
class Board:
    source: str
    nets: dict[int, str] = field(default_factory=dict)
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    pads: list[Pad] = field(default_factory=list)
    footprints: list[Footprint] = field(default_factory=list)
    arcs: list[Arc] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)
    outline: list[tuple[tuple[float, float], tuple[float, float]]] = \
        field(default_factory=list)   # Edge.Cuts segments
    copper_thickness_mm: float = 0.035        # 1 oz, unless the file says
    copper_from_stackup: bool = False         # did we read a real weight?
    board_thickness_mm: float = 1.6           # typical, unless the file says
    dielectric_er: float = 4.5                # FR4, unless the stackup says
    layers_cu: tuple[str, ...] = ("F.Cu", "B.Cu")

    def net_name(self, n: int) -> str:
        return self.nets.get(n, f"net#{n}")

    def items_of_net(self, n: int):
        return ([t for t in self.tracks if t.net == n],
                [v for v in self.vias if v.net == n],
                [p for p in self.pads if p.net == n])

    def zones_of_net(self, n: int) -> list[Zone]:
        return [z for z in self.zones if z.net == n]

    def extent(self) -> tuple[float, float, float, float]:
        """(min_x, min_y, max_x, max_y) of everything — the drawing box."""
        xs, ys = [], []
        if self.outline:
            for (x1, y1), (x2, y2) in self.outline:
                xs += [x1, x2]
                ys += [y1, y2]
        for t in self.tracks:
            xs += [t.start[0], t.end[0]]
            ys += [t.start[1], t.end[1]]
        for p in self.pads:
            xs.append(p.at[0])
            ys.append(p.at[1])
        for v in self.vias:
            xs.append(v.at[0])
            ys.append(v.at[1])
        for z in self.zones:
            for (x, y) in z.polygon:
                xs.append(x)
                ys.append(y)
        if not xs:
            return (0.0, 0.0, 10.0, 10.0)
        return (min(xs), min(ys), max(xs), max(ys))

    def outline_rect(self) -> tuple[float, float, float, float]:
        """The substrate rectangle: Edge.Cuts bbox if present, else the
        copper bbox grown by a 2 mm margin (a board always has a border)."""
        if self.outline:
            xs, ys = [], []
            for (x1, y1), (x2, y2) in self.outline:
                xs += [x1, x2]
                ys += [y1, y2]
            return (min(xs), min(ys), max(xs), max(ys))
        lo_x, lo_y, hi_x, hi_y = self.extent()
        m = 2.0
        return (lo_x - m, lo_y - m, hi_x + m, hi_y + m)


def _compose(fx, fy, a_rad):
    def w(px, py):
        return (fx + px * math.cos(a_rad) + py * math.sin(a_rad),
                fy - px * math.sin(a_rad) + py * math.cos(a_rad))
    return w


def _is_body_layer(layer: str) -> bool:
    return any(k in layer for k in ("SilkS", "Fab", "CrtYd"))


# ---------------------------------------------------------------------------
# arc geometry: a KiCad arc is 3 points (start, mid, end) on a circle
# ---------------------------------------------------------------------------

def _arc_polyline(s: tuple[float, float], m: tuple[float, float],
                  e: tuple[float, float], max_step_deg: float = 3.0
                  ) -> list[tuple[float, float]]:
    """Tessellate the arc start->mid->end into a world polyline. If the
    three points are (near) colinear, degrade to the straight chord —
    never raise, because a malformed arc must not sink the whole board."""
    ax, ay = s
    bx, by = m
    cx, cy = e
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [s, e]
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    o = (ux, uy)
    r = math.dist(o, s)
    if r < 1e-9:
        return [s, e]
    a_s = math.atan2(ay - uy, ax - ux)
    a_m = math.atan2(by - uy, bx - ux)
    a_e = math.atan2(cy - uy, cx - ux)

    # sweep from start to end that PASSES THROUGH mid
    def norm(x):
        while x <= -math.pi:
            x += 2 * math.pi
        while x > math.pi:
            x -= 2 * math.pi
        return x

    # try counter-clockwise; if mid isn't on that sweep, go clockwise
    sweep_ccw = norm(a_e - a_s)
    if sweep_ccw < 0:
        sweep_ccw += 2 * math.pi
    mid_ccw = norm(a_m - a_s)
    if mid_ccw < 0:
        mid_ccw += 2 * math.pi
    if mid_ccw <= sweep_ccw + 1e-9:
        sweep = sweep_ccw
        direction = 1.0
    else:
        sweep = 2 * math.pi - sweep_ccw
        direction = -1.0

    n = max(2, int(math.ceil(math.degrees(sweep) / max_step_deg)))
    n = min(n, 256)
    pts = []
    for i in range(n + 1):
        a = a_s + direction * sweep * (i / n)
        pts.append((ux + r * math.cos(a), uy + r * math.sin(a)))
    pts[0] = s
    pts[-1] = e
    return pts


def _emit_arc(b: Board, pts: list[tuple[float, float]], width: float,
              layer: str, net: int) -> None:
    """Record the arc for rendering and emit its chords as Track segments
    so connectivity/clearance/current/length all see it with no special
    cases anywhere downstream."""
    if len(pts) < 2:
        return
    b.arcs.append(Arc(pts=pts, width=width, layer=layer, net=net))
    for i in range(len(pts) - 1):
        b.tracks.append(Track(start=pts[i], end=pts[i + 1], width=width,
                              layer=layer, net=net, arc=True))


# ---------------------------------------------------------------------------
# stackup: real copper weight and dielectric, if the file carries them
# ---------------------------------------------------------------------------

def _read_stackup(root: list, b: Board) -> None:
    setup = S.child(root, "setup")
    stack = S.child(setup, "stackup") if setup else None
    if not stack:
        # older files sometimes put a bare thickness on setup
        if setup is not None:
            th = S.value(setup, "pcb_thickness", None)
            if th is not None:
                try:
                    b.board_thickness_mm = float(th)
                except (TypeError, ValueError):
                    pass
        return
    total_diel = 0.0
    ers = []
    for layer in S.children(stack, "layer"):
        name = str(layer[1]) if len(layer) >= 2 else ""
        ltype = str(S.value(layer, "type", ""))
        thick = S.value(layer, "thickness", None)
        try:
            thick = float(thick) if thick is not None else None
        except (TypeError, ValueError):
            thick = None
        if "copper" in ltype or name in ("F.Cu", "B.Cu"):
            if thick and name == "F.Cu":
                b.copper_thickness_mm = thick
                b.copper_from_stackup = True
            elif thick and not b.copper_from_stackup:
                b.copper_thickness_mm = thick
                b.copper_from_stackup = True
        else:
            if thick:
                total_diel += thick
            er = S.value(layer, "epsilon_r", None)
            if er is not None:
                try:
                    ers.append(float(er))
                except (TypeError, ValueError):
                    pass
    if total_diel > 0:
        b.board_thickness_mm = round(total_diel, 4)
    if ers:
        b.dielectric_er = round(sum(ers) / len(ers), 3)


# ---------------------------------------------------------------------------
# zones: filled copper polygons per layer
# ---------------------------------------------------------------------------

def _read_zone(zone: list, b: Board) -> None:
    net = int(S.value(zone, "net", 0))
    zlayers = [str(v) for v in S.values(zone, "layers")]
    if not zlayers:
        one = S.value(zone, "layer", None)
        if one is not None:
            zlayers = [str(one)]
    # each filled_polygon is one island; it may name its own layer
    fps = S.children(zone, "filled_polygon")
    if not fps:
        return
    for fp in fps:
        flayer = S.value(fp, "layer", None)
        layer = str(flayer) if flayer is not None else (
            zlayers[0] if zlayers else "F.Cu")
        pts_node = S.child(fp, "pts")
        if not pts_node:
            continue
        ring = [(float(xy[1]), float(xy[2]))
                for xy in S.children(pts_node, "xy") if len(xy) >= 3]
        if len(ring) >= 3:
            b.zones.append(Zone(net=net, layer=layer, polygon=ring))


def parse_board(path: str | Path) -> Board:
    p = Path(path)
    if not p.exists():
        raise BadBoardError(f"board not found: {p}",
                            suggestion="check the path")
    text = p.read_text(encoding="utf-8", errors="replace")
    root = S.parse(text, p.name)
    if not root or root[0] != "kicad_pcb":
        raise BadBoardError(
            f"{p.name} is not a kicad_pcb file (toplevel is "
            f"{root[0] if root else 'empty'})",
            suggestion="pcbsight reads KiCad .kicad_pcb boards")

    b = Board(source=p.name)

    _read_stackup(root, b)

    for net in S.children(root, "net"):
        if len(net) >= 3:
            b.nets[int(net[1])] = str(net[2])
        elif len(net) == 2:
            b.nets[int(net[1])] = f"net#{net[1]}"

    for seg in S.children(root, "segment"):
        st, en = S.child(seg, "start"), S.child(seg, "end")
        if not st or not en:
            continue
        b.tracks.append(Track(
            start=(float(st[1]), float(st[2])),
            end=(float(en[1]), float(en[2])),
            width=float(S.value(seg, "width", 0.0)),
            layer=str(S.value(seg, "layer", "F.Cu")),
            net=int(S.value(seg, "net", 0))))

    # arc tracks (KiCad 7/8) — tessellate into segments + keep the curve
    for arc in S.children(root, "arc"):
        st, mid, en = (S.child(arc, "start"), S.child(arc, "mid"),
                       S.child(arc, "end"))
        if not st or not mid or not en:
            continue
        pts = _arc_polyline((float(st[1]), float(st[2])),
                            (float(mid[1]), float(mid[2])),
                            (float(en[1]), float(en[2])))
        _emit_arc(b, pts, width=float(S.value(arc, "width", 0.0)),
                  layer=str(S.value(arc, "layer", "F.Cu")),
                  net=int(S.value(arc, "net", 0)))

    for via in S.children(root, "via"):
        at = S.child(via, "at")
        if not at:
            continue
        lay = S.values(via, "layers")
        b.vias.append(Via(
            at=(float(at[1]), float(at[2])),
            size=float(S.value(via, "size", 0.6)),
            drill=float(S.value(via, "drill", 0.3)),
            net=int(S.value(via, "net", 0)),
            layers=(str(lay[0]), str(lay[1])) if len(lay) >= 2
            else ("F.Cu", "B.Cu")))

    for zone in S.children(root, "zone"):
        _read_zone(zone, b)

    # board outline: Edge.Cuts graphics on the root (lines, rects, arcs)
    for gr in (S.children(root, "gr_line") + S.children(root, "gr_rect")):
        if str(S.value(gr, "layer", "")) != "Edge.Cuts":
            continue
        st, en = S.child(gr, "start"), S.child(gr, "end")
        if not st or not en:
            continue
        s = (float(st[1]), float(st[2]))
        e = (float(en[1]), float(en[2]))
        if gr[0] == "gr_rect":
            x1, y1, x2, y2 = s[0], s[1], e[0], e[1]
            b.outline += [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)),
                          ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]
        else:
            b.outline.append((s, e))
    for ga in S.children(root, "gr_arc"):
        if str(S.value(ga, "layer", "")) != "Edge.Cuts":
            continue
        st, mid, en = (S.child(ga, "start"), S.child(ga, "mid"),
                       S.child(ga, "end"))
        if not st or not mid or not en:
            continue
        pts = _arc_polyline((float(st[1]), float(st[2])),
                            (float(mid[1]), float(mid[2])),
                            (float(en[1]), float(en[2])))
        for i in range(len(pts) - 1):
            b.outline.append((pts[i], pts[i + 1]))

    for fp in (S.children(root, "footprint") + S.children(root, "module")):
        ref, value = "?", ""
        for prop in S.children(fp, "property"):
            if len(prop) >= 3 and prop[1] == "Reference":
                ref = str(prop[2])
            if len(prop) >= 3 and prop[1] == "Value":
                value = str(prop[2])
        for txt in S.children(fp, "fp_text"):
            if len(txt) >= 3 and txt[1] == "reference":
                ref = str(txt[2])
            if len(txt) >= 3 and txt[1] == "value":
                value = str(txt[2])
        fat = S.child(fp, "at")
        fx, fy = (float(fat[1]), float(fat[2])) if fat else (0.0, 0.0)
        frot = float(fat[3]) if fat and len(fat) >= 4 else 0.0
        flayer = str(S.value(fp, "layer", "F.Cu"))
        a = math.radians(frot)
        w = _compose(fx, fy, a)

        fpobj = Footprint(ref=ref, value=value, at=(fx, fy), rot=frot,
                          layer=flayer)

        for pad in S.children(fp, "pad"):
            if len(pad) < 3:
                continue
            pname = str(pad[1])
            ptype = str(pad[2])                  # smd | thru_hole | np_...
            pat = S.child(pad, "at")
            px, py = (float(pat[1]), float(pat[2])) if pat else (0.0, 0.0)
            prot = float(pat[3]) if pat and len(pat) >= 4 else 0.0
            wx, wy = w(px, py)
            size = S.child(pad, "size")
            shape = str(pad[3]) if len(pad) >= 4 else "circle"
            netc = S.child(pad, "net")
            pobj = Pad(
                ref=ref, name=pname, at=(wx, wy),
                size=(float(size[1]), float(size[2])) if size else (1.0, 1.0),
                shape=shape,
                net=int(netc[1]) if netc else 0,
                layers=tuple(str(v) for v in S.values(pad, "layers")),
                through=ptype == "thru_hole",
                rot=(frot + prot) % 360.0)
            b.pads.append(pobj)
            fpobj.pads.append(pobj)

        # body outline: silk / fab / courtyard graphics, composed to world
        for g in (S.children(fp, "fp_line") + S.children(fp, "fp_rect")):
            if not _is_body_layer(str(S.value(g, "layer", ""))):
                continue
            st, en = S.child(g, "start"), S.child(g, "end")
            if not st or not en:
                continue
            s = w(float(st[1]), float(st[2]))
            e = w(float(en[1]), float(en[2]))
            if g[0] == "fp_rect":
                c = [w(float(st[1]), float(st[2])),
                     w(float(en[1]), float(st[2])),
                     w(float(en[1]), float(en[2])),
                     w(float(st[1]), float(en[2])),
                     w(float(st[1]), float(st[2]))]
                fpobj.body.append(c)
            else:
                fpobj.body.append([s, e])
        for g in S.children(fp, "fp_arc"):
            if not _is_body_layer(str(S.value(g, "layer", ""))):
                continue
            st, mid, en = (S.child(g, "start"), S.child(g, "mid"),
                           S.child(g, "end"))
            if not st or not mid or not en:
                continue
            fpobj.body.append(_arc_polyline(
                w(float(st[1]), float(st[2])),
                w(float(mid[1]), float(mid[2])),
                w(float(en[1]), float(en[2]))))
        for g in S.children(fp, "fp_poly"):
            if not _is_body_layer(str(S.value(g, "layer", ""))):
                continue
            pts = S.child(g, "pts")
            if not pts:
                continue
            poly = [w(float(xy[1]), float(xy[2]))
                    for xy in S.children(pts, "xy")]
            if poly:
                fpobj.body.append(poly + [poly[0]])

        # no graphics? infer the body from the pad bbox (+0.3 mm) so a
        # part is never invisible — a courtyard is better than nothing
        if not fpobj.body and fpobj.pads:
            x1, y1, x2, y2 = fpobj.pad_bbox()
            m = 0.4
            fpobj.body = [[(x1 - m, y1 - m), (x2 + m, y1 - m),
                           (x2 + m, y2 + m), (x1 - m, y2 + m),
                           (x1 - m, y1 - m)]]
            fpobj.body_inferred = True

        b.footprints.append(fpobj)

    if not b.tracks and not b.pads and not b.zones:
        raise BadBoardError(
            f"{p.name} has no copper (no segments, no pads, no zones)",
            suggestion="is this a project file (.kicad_pro) instead of "
                       "the board (.kicad_pcb)?")
    return b


def pad_on_layer(pad: Pad, layer: str) -> bool:
    if pad.through:
        return True
    for pl in pad.layers:
        if pl == layer or pl.startswith("*"):
            return True
    return False
