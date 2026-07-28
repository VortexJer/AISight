"""Author a board from electrical INTENT, not from copper coordinates.

    d = Design("mando")
    u = d.part("IC_SOP8", "U1", value="TP4056", lcsc="C16581")
    c = d.part("C_0402", "C1", value="10uF", lcsc="C15525")
    d.place(u, 10, 10); d.place(c, 14, 10)
    d.net("VBAT", u["3"], c["1"])
    d.net("GND",  u["2"], c["2"])
    d.autoroute()
    d.save("mando.kicad_pcb")          # -> pcbsight inspect validates it

The point: you declare which PINS connect (a net), and the tool owns the
error-prone geometry — footprint placement, net numbering, routing. That
is what makes the result correct by construction instead of the hand-laid
copper an AI gets wrong. pcbsight is then the acceptance test.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import library as L
from .router import Router


@dataclass
class Pin:
    comp: "Component"
    name: str

    def world(self) -> tuple[float, float]:
        return self.comp.pad_world(self.name)

    @property
    def through(self) -> bool:
        return self.comp.footprint_pad(self.name).through


@dataclass
class Component:
    ref: str
    fp: L.Footprint
    value: str = ""
    lcsc: str = ""
    at: tuple[float, float] = (0.0, 0.0)
    rot: float = 0.0

    def __getitem__(self, pin_name: str) -> Pin:
        if pin_name not in self.fp.pin_names():
            raise KeyError(
                f"{self.ref} ({self.fp.name}) has no pin '{pin_name}'; "
                f"pins are {self.fp.pin_names()}")
        return Pin(self, pin_name)

    def footprint_pad(self, name: str) -> L.PadDef:
        return next(p for p in self.fp.pads if p.name == name)

    def pad_world(self, name: str) -> tuple[float, float]:
        p = self.footprint_pad(name)
        a = math.radians(self.rot)
        lx, ly = p.at
        return (self.at[0] + lx * math.cos(a) + ly * math.sin(a),
                self.at[1] - lx * math.sin(a) + ly * math.cos(a))


class Design:
    def __init__(self, name: str = "board"):
        self.name = name
        self.components: list[Component] = []
        self.nets: dict[str, list[Pin]] = {}
        self.net_width: dict[str, float] = {}
        self._pours: list[tuple[str, str, float]] = []
        self._manual: dict[str, list] = {}      # net -> [(layer,width,pts)]
        self._manual_nets: set[str] = set()
        self._manual_vias: list[tuple] = []
        self._escape_segs: list[tuple] = []     # (net, width, [p0,p1]) world
        self._segments: list[str] = []
        self._vias: list[str] = []
        self._routed = False

    # --- authoring ------------------------------------------------------
    def part(self, footprint: str, ref: str, value: str = "",
             lcsc: str = "") -> Component:
        if any(c.ref == ref for c in self.components):
            raise ValueError(f"duplicate reference {ref}")
        c = Component(ref=ref, fp=L.get(footprint), value=value, lcsc=lcsc)
        self.components.append(c)
        return c

    def place(self, comp: Component, x: float, y: float,
              rot: float = 0.0) -> Component:
        comp.at = (float(x), float(y))
        comp.rot = float(rot)
        return comp

    def net(self, name: str, *pins: Pin, width: float | None = None) -> None:
        self.nets.setdefault(name, [])
        for p in pins:
            self.nets[name].append(p)
        if width is not None:
            self.net_width[name] = width

    def pour(self, name: str, layer: str = "F.Cu", inset: float = 1.0
             ) -> None:
        """Flood a net as a copper plane over the whole board. This is how
        a ground net closes on a real board — every pad of the net sits on
        the fill — so it is not routed pad-to-pad; pcbsight reads the pour
        and counts those pads as connected."""
        self.nets.setdefault(name, [])
        self._pours.append((name, layer, inset))

    def _poured(self) -> set[str]:
        return {n for n, _l, _i in self._pours}

    def route(self, name: str, waypoints, layer: str = "F.Cu",
              width: float = 0.25) -> None:
        """Lay a net's copper by hand, as a polyline of world points.
        This is how a small board is really routed — place, then draw each
        trace deliberately — and it closes exactly the fine-pitch escapes
        the maze router cannot. pcbsight then proves it is clean. A net can
        take several route() calls (branches); the autorouter skips any net
        routed this way."""
        pts = [(float(x), float(y)) for x, y in waypoints]
        self._manual.setdefault(name, [])
        self._manual[name].append((layer, width, pts))
        self._manual_nets.add(name)

    def via(self, name: str, x: float, y: float, size: float = 0.6,
            drill: float = 0.3) -> None:
        """Drop a via on a net (to hop layers in a hand route)."""
        self._manual_vias.append((name, float(x), float(y), size, drill))

    # --- geometry -------------------------------------------------------
    def _extent(self, margin: float) -> tuple[float, float, float, float]:
        xs, ys = [], []
        for c in self.components:
            hw, hh = c.fp.courtyard[0] / 2, c.fp.courtyard[1] / 2
            xs += [c.at[0] - hw, c.at[0] + hw]
            ys += [c.at[1] - hh, c.at[1] + hh]
        if not xs:
            return (0.0, 0.0, 20.0, 20.0)
        return (min(xs) - margin, min(ys) - margin,
                max(xs) + margin, max(ys) + margin)

    def net_ids(self) -> dict[str, int]:
        return {name: i + 1 for i, name in enumerate(sorted(self.nets))}

    # --- routing --------------------------------------------------------
    def _escape(self, pin, length: float):
        """A pad's escape point: `length` mm straight out from the pad,
        PERPENDICULAR to the pad row (so it leaves between the neighbours,
        not through them), on the side away from the footprint centre.
        Routing between escape points instead of pads keeps the maze
        router off the fine-pitch pad rows."""
        c = pin.comp
        px, py = pin.world()
        others = [c.pad_world(pd.name) for pd in c.fp.pads
                  if pd.name != pin.name]
        if others:
            nb = min(others, key=lambda o: (o[0] - px) ** 2 + (o[1] - py) ** 2)
            rx, ry = px - nb[0], py - nb[1]           # neighbour -> pad
            L = math.hypot(rx, ry) or 1.0
            nx, ny = -ry / L, rx / L                  # perpendicular to row
            if (px - c.at[0]) * nx + (py - c.at[1]) * ny < 0:
                nx, ny = -nx, -ny                     # point away from centre
        else:
            dx, dy = px - c.at[0], py - c.at[1]
            if abs(dx) >= abs(dy):
                nx, ny = (1.0 if dx >= 0 else -1.0), 0.0
            else:
                nx, ny = 0.0, (1.0 if dy >= 0 else -1.0)
        return (px, py), (px + nx * length, py + ny * length)

    def autoroute(self, default_width: float = 0.25, margin: float = 2.5,
                  grid: float = 0.2, clear: float = 0.25,
                  escape_len: float = 1.0) -> list[str]:
        """Route every declared net with the shipped maze router. Returns
        the list of nets it could NOT fully route (empty == success).

        grid: cell size — finer escapes fine-pitch parts (slower).
        clear: routing clearance — keep it >= the clearance you inspect
        with, or the router lays copper pcbsight then flags."""
        x1, y1, x2, y2 = self._extent(margin)
        w, h = x2 - x1, y2 - y1
        self._off = (x1, y1)                 # shift into the router's box
        r = Router(w, h, margin=margin, grid=grid, clear=clear)
        ids = self.net_ids()

        def sh(p):
            return (p[0] - x1, p[1] - y1)

        # block every pad as an obstacle owned by its net
        for c in self.components:
            for pad in c.fp.pads:
                wx, wy = c.pad_world(pad.name)
                netname = self._net_of(c, pad.name)
                nid = ids.get(netname, 0)
                bx, by = sh((wx, wy))
                r.block_pad(bx, by, pad.size[0], pad.size[1], nid,
                            through=pad.through)
        r.block_edge()

        poured = self._poured()
        failed = []
        for name in sorted(self.nets):
            if name in poured or name in self._manual_nets:
                continue                     # plane / hand-routed already
            pins = self.nets[name]
            if len(pins) < 2:
                continue
            width = self.net_width.get(name, default_width)
            pads = []
            for p in pins:
                if escape_len > 1e-6:
                    (px, py), (ex, ey) = self._escape(p, escape_len)
                    self._escape_segs.append((name, width,
                                              [(px, py), (ex, ey)]))
                    r.block_pad(*sh((ex, ey)), 0.3, 0.3, ids[name])
                    pads.append((*sh((ex, ey)), p.through))
                else:
                    wx, wy = p.world()
                    pads.append((*sh((wx, wy)), p.through))
            ok = r.route(ids[name], pads, width)
            if not ok:
                failed.append(name)
        # shift routed geometry back to world coordinates on emit
        self._segments = r.segments
        self._vias = r.vias
        self._routed = True
        self._failed = failed
        return failed

    def route_pro(self, grid: float = 0.15, clear: float = 0.2,
                  margin: float = 2.5) -> list[str]:
        """Route every net with the clearance-correct A* autorouter
        (pcbsight.aroute). Clean by construction — a routed board has no
        clearance findings. GND is routed as a normal net here (no plane),
        so nothing is left to a pour. Returns the nets it could not
        complete (empty == fully routed)."""
        from .aroute import ARouter
        x1, y1, x2, y2 = self._extent(margin)
        r = ARouter(x1, y1, x2 - x1, y2 - y1, grid=grid, clearance=clear)
        ids = self.net_ids()
        id2name = {v: k for k, v in ids.items()}
        for c in self.components:
            for pad in c.fp.pads:
                nid = ids.get(self._net_of(c, pad.name), 0)
                wx, wy = c.pad_world(pad.name)
                r.add_pad(wx, wy, pad.size[0], pad.size[1], nid, pad.through)
        nets = []
        for name in sorted(self.nets):
            pins = self.nets[name]
            if len(pins) < 2 or name in self._poured():
                continue
            terms = [(*p.world(), p.through) for p in pins]
            # signals default to a thin 0.15 mm so they escape fine pitch
            # (USB-C 0.5 mm, TSSOP 0.65 mm); power nets set their own width
            nets.append((ids[name], terms, self.net_width.get(name, 0.15)))
        failed = r.route_all(nets)
        for (ax, ay, bx, by, width, layer, net) in r.out_segs:
            nm = id2name[net]
            self._manual.setdefault(nm, []).append(
                (layer, width, [(ax, ay), (bx, by)]))
        for (vx, vy, size, net) in r.out_vias:
            self._manual_vias.append((id2name[net], vx, vy, size, size / 2))
        self._routed = True
        self._failed = [id2name[f] for f in failed]
        return self._failed

    def _net_of(self, comp: Component, pin_name: str) -> str:
        for name, pins in self.nets.items():
            if any(p.comp is comp and p.name == pin_name for p in pins):
                return name
        return ""

    # --- emit -----------------------------------------------------------
    def to_kicad(self, margin: float = 2.5) -> str:
        ids = self.net_ids()
        x1, y1, x2, y2 = self._extent(margin)
        ox, oy = getattr(self, "_off", (x1, y1))
        lines = ['(kicad_pcb (version 20221018) (generator pcbsight)']
        lines.append('  (net 0 "")')
        for name, i in ids.items():
            lines.append(f'  (net {i} "{name}")')

        # board outline
        lines.append(f'  (gr_rect (start {x1:.3f} {y1:.3f}) '
                     f'(end {x2:.3f} {y2:.3f}) (layer "Edge.Cuts"))')

        # footprints, pads carry their net
        for c in self.components:
            lines.append(f'  (footprint "{c.fp.name}" (at {c.at[0]:.3f} '
                         f'{c.at[1]:.3f} {c.rot:.3f}) (layer "F.Cu")')
            lines.append(f'    (property "Reference" "{c.ref}" (at 0 0))')
            if c.value:
                lines.append(f'    (property "Value" "{c.value}" (at 0 0))')
            for pad in c.fp.pads:
                netname = self._net_of(c, pad.name)
                nid = ids.get(netname, 0)
                ptype = "thru_hole" if pad.through else "smd"
                lay = " ".join(f'"{L_}"' for L_ in pad.layers)
                lines.append(
                    f'    (pad "{pad.name}" {ptype} {pad.shape} '
                    f'(at {pad.at[0]:.3f} {pad.at[1]:.3f}) '
                    f'(size {pad.size[0]:.3f} {pad.size[1]:.3f}) '
                    f'(layers {lay}) (net {nid} "{netname}"))')
            lines.append('  )')

        # copper planes (pours): a rectangle inset from the outline
        for name, layer, inset in self._pours:
            nid = ids[name]
            zx1, zy1 = x1 + inset, y1 + inset
            zx2, zy2 = x2 - inset, y2 - inset
            lines.append(
                f'  (zone (net {nid}) (net_name "{name}") (layer "{layer}")')
            lines.append(f'    (filled_polygon (layer "{layer}")')
            lines.append(f'      (pts (xy {zx1:.3f} {zy1:.3f}) '
                         f'(xy {zx2:.3f} {zy1:.3f}) (xy {zx2:.3f} {zy2:.3f}) '
                         f'(xy {zx1:.3f} {zy2:.3f}))))')

        # escape stubs off each pad (world coordinates)
        for name, width, pts in self._escape_segs:
            nid = ids[name]
            lines.append(
                f'  (segment (start {pts[0][0]:.3f} {pts[0][1]:.3f}) '
                f'(end {pts[1][0]:.3f} {pts[1][1]:.3f}) (width {width}) '
                f'(layer "F.Cu") (net {nid}))')

        # hand-routed copper (already in world coordinates)
        for name, routes in self._manual.items():
            nid = ids[name]
            for layer, width, pts in routes:
                for i in range(len(pts) - 1):
                    a, b = pts[i], pts[i + 1]
                    lines.append(
                        f'  (segment (start {a[0]:.3f} {a[1]:.3f}) '
                        f'(end {b[0]:.3f} {b[1]:.3f}) (width {width}) '
                        f'(layer "{layer}") (net {nid}))')
        for name, x, y, size, drill in self._manual_vias:
            nid = ids[name]
            lines.append(f'  (via (at {x:.3f} {y:.3f}) (size {size}) '
                         f'(drill {drill}) (layers "F.Cu" "B.Cu") '
                         f'(net {nid}))')

        # routed copper — the router worked in a shifted box; put it back
        for s in self._segments:
            lines.append(self._unshift(s, ox, oy))
        for v in self._vias:
            lines.append(self._unshift(v, ox, oy))

        lines.append(')')
        return "\n".join(lines) + "\n"

    @staticmethod
    def _unshift(line: str, ox: float, oy: float) -> str:
        """The router emits (start X Y)/(end X Y)/(at X Y) in its own box;
        add the offset back so the emitted board is in world space."""
        import re

        def repl(m):
            tag, a, b = m.group(1), float(m.group(2)), float(m.group(3))
            return f'({tag} {a + ox:.3f} {b + oy:.3f}'
        return re.sub(r'\((start|end|at) '
                      r'(-?\d+\.?\d*) (-?\d+\.?\d*)', repl, line)

    def save(self, path: str, margin: float = 2.5) -> None:
        if not self._routed:
            self.autoroute(margin=margin)
        from pathlib import Path
        Path(path).write_text(self.to_kicad(margin=margin), encoding="utf-8")

    # --- fabrication outputs -------------------------------------------
    def bom(self) -> list[dict]:
        groups: dict[tuple, list[str]] = {}
        meta: dict[tuple, tuple] = {}
        for c in self.components:
            key = (c.value, c.fp.name, c.lcsc)
            groups.setdefault(key, []).append(c.ref)
            meta[key] = (c.value, c.fp.name, c.lcsc)
        rows = []
        for key, refs in groups.items():
            value, fp, lcsc = meta[key]
            rows.append({"Comment": value or fp, "Designator": ",".join(
                sorted(refs)), "Footprint": fp, "LCSC": lcsc})
        return sorted(rows, key=lambda r: r["Designator"])

    def cpl(self) -> list[dict]:
        return [{"Designator": c.ref, "Mid X": round(c.at[0], 3),
                 "Mid Y": round(c.at[1], 3), "Layer": "Top",
                 "Rotation": round(c.rot, 1)}
                for c in sorted(self.components, key=lambda c: c.ref)]
