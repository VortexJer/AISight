"""Board electrical checks: connectivity, clearance, current, pairs.

Everything a layout reviewer eyeballs, computed:

  * connectivity - union-find over copper that actually touches, so an
    open net is N islands, not a feeling;
  * clearance - exact segment-to-segment distances minus copper widths;
  * current capacity - IPC-2221 external-layer formula per net;
  * differential pairs - found by net NAME (_P/_N and +/-), then width
    and length symmetry measured.

Geometry is treated as segments-with-width and pads-as-discs/rects;
that is exact for clearance between tracks and conservative for pads.
"""

from __future__ import annotations

import math

from .board import Board, Pad, Track, Zone, pad_on_layer

CLEARANCE_DEFAULT = 0.2      # mm — a common fab minimum; overridable
DT_DEFAULT = 10.0            # deg C rise for the IPC current table


def _seg_seg_dist(a1, a2, b1, b2) -> float:
    """Min distance between two 2D segments."""
    def dot(u, v):
        return u[0] * v[0] + u[1] * v[1]

    def pt_seg(p, s1, s2):
        d = (s2[0] - s1[0], s2[1] - s1[1])
        L2 = dot(d, d)
        if L2 <= 1e-18:
            return math.dist(p, s1)
        t = max(0.0, min(1.0, dot((p[0] - s1[0], p[1] - s1[1]), d) / L2))
        return math.dist(p, (s1[0] + t * d[0], s1[1] + t * d[1]))

    # if they intersect, distance is 0
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])

    if (ccw(a1, a2, b1) * ccw(a1, a2, b2) < 0
            and ccw(b1, b2, a1) * ccw(b1, b2, a2) < 0):
        return 0.0
    return min(pt_seg(a1, b1, b2), pt_seg(a2, b1, b2),
               pt_seg(b1, a1, a2), pt_seg(b2, a1, a2))


def _pad_radius(p: Pad) -> float:
    """Conservative pad extent (half the max dimension)."""
    return max(p.size) / 2.0


def _seg_pad_dist(a1, a2, pad: Pad) -> float:
    """Distance from a track segment to a pad's RECTANGLE (respecting the
    pad's rotation). A circle of the long side over-states an elongated
    pad and would flag a trace escaping cleanly past its narrow edge —
    which is exactly how fine-pitch pins are routed."""
    cx, cy = pad.at
    hw, hh = pad.size[0] / 2.0, pad.size[1] / 2.0
    ang = math.radians(pad.rot)
    ca, sa = math.cos(-ang), math.sin(-ang)

    def local(p):
        dx, dy = p[0] - cx, p[1] - cy
        return (dx * ca - dy * sa, dx * sa + dy * ca)

    l1, l2 = local(a1), local(a2)

    def inside(p):
        return -hw <= p[0] <= hw and -hh <= p[1] <= hh

    if inside(l1) or inside(l2):
        return 0.0
    corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    best = float("inf")
    for i in range(4):
        best = min(best, _seg_seg_dist(l1, l2, corners[i],
                                       corners[(i + 1) % 4]))
    return best


# ---------------------------------------------------------------------------
# polygon geometry — for copper pours (zones)
# ---------------------------------------------------------------------------

def _point_in_poly(pt, poly) -> bool:
    """Even-odd ray cast. poly is a ring of (x, y)."""
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and \
                (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-30) + xi):
            inside = not inside
        j = i
    return inside


def _pt_poly_edge_dist(pt, poly) -> float:
    """Min distance from a point to the polygon's boundary edges."""
    best = float("inf")
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        best = min(best, _seg_seg_dist(pt, pt, a, b))
    return best


def _seg_touches_poly(p1, p2, poly, tol: float) -> bool:
    """Does a track (segment with half-width tol) touch the pour fill?
    True if an endpoint is inside, or the segment runs within tol of any
    boundary edge (i.e. it sits on the copper)."""
    if _point_in_poly(p1, poly) or _point_in_poly(p2, poly):
        return True
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if _seg_seg_dist(p1, p2, a, b) <= tol + 1e-6:
            return True
    return False


def _point_or_near(poly, pt, r: float) -> bool:
    return _point_in_poly(pt, poly) or _pt_poly_edge_dist(pt, poly) <= r + 1e-6


def _polys_overlap(pa, pb) -> bool:
    return (any(_point_in_poly(v, pb) for v in pa)
            or any(_point_in_poly(v, pa) for v in pb))


def _bbox_far(b1, b2, gap: float) -> bool:
    """True if two (x1,y1,x2,y2) bboxes cannot be within `gap`."""
    return (b1[2] < b2[0] - gap or b1[0] > b2[2] + gap
            or b1[3] < b2[1] - gap or b1[1] > b2[3] + gap)


class _Grid:
    """A uniform spatial hash so 'which pairs are close?' costs ~O(n)
    instead of O(n^2). Each item registers under every cell its
    (already-inflated) bbox overlaps; two items whose inflated bboxes
    overlap ALWAYS share a cell, so candidate_pairs() is a safe superset
    of the truly-close pairs — the exact test then filters it. Without
    this a 4000-track board takes ~30 s; with it, well under a second."""

    __slots__ = ("cell", "buckets")

    def __init__(self, cell: float):
        self.cell = cell
        self.buckets: dict[tuple[int, int], list[int]] = {}

    def insert(self, idx: int, bbox) -> None:
        c = self.cell
        x1, y1, x2, y2 = bbox
        for ix in range(int(math.floor(x1 / c)), int(math.floor(x2 / c)) + 1):
            for iy in range(int(math.floor(y1 / c)),
                            int(math.floor(y2 / c)) + 1):
                self.buckets.setdefault((ix, iy), []).append(idx)

    def candidate_pairs(self):
        seen: set[tuple[int, int]] = set()
        for bucket in self.buckets.values():
            m = len(bucket)
            for i in range(m):
                for j in range(i + 1, m):
                    a, b = bucket[i], bucket[j]
                    key = (a, b) if a < b else (b, a)
                    if key not in seen:
                        seen.add(key)
                        yield key


def _conn_item_bbox(kind: str, o) -> tuple[float, float, float, float]:
    """Bbox for the connectivity grid, inflated by the item's OWN reach
    plus a hair. Two items touch when their centres are within rA+rB, and
    each item contributes its own r here, so a touching pair's inflated
    bboxes always overlap — no touch is ever pruned away."""
    m = 0.01
    if kind == "t":
        r = o.width / 2 + m
        return (min(o.start[0], o.end[0]) - r, min(o.start[1], o.end[1]) - r,
                max(o.start[0], o.end[0]) + r, max(o.start[1], o.end[1]) + r)
    if kind == "v":
        r = o.size / 2 + m
        return (o.at[0] - r, o.at[1] - r, o.at[0] + r, o.at[1] + r)
    if kind == "p":
        r = max(o.size) / 2 + m
        return (o.at[0] - r, o.at[1] - r, o.at[0] + r, o.at[1] + r)
    # zone: its polygon bbox — items sitting on the fill share its cells
    return o.bbox()


# ---------------------------------------------------------------------------
# connectivity
# ---------------------------------------------------------------------------

def connectivity(board: Board) -> list[dict]:
    """Per net: how many electrically continuous islands the copper
    forms. 1 island = routed; 2+ = an open. Pads with no copper at all
    are the classic 'forgot to route it' case."""
    out = []
    for net_id, net_name in sorted(board.nets.items()):
        if net_id == 0:
            continue                          # KiCad's "no net"
        tracks, vias, pads = board.items_of_net(net_id)
        zones = board.zones_of_net(net_id)
        items: list[tuple[str, object]] = (
            [("t", t) for t in tracks] + [("v", v) for v in vias]
            + [("p", p) for p in pads] + [("z", z) for z in zones])
        if not items:
            continue
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i, j):
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[ri] = rj

        def touches(ka, a, kb, b) -> bool:
            if ka == "t" and kb == "t":
                if a.layer != b.layer:
                    return False
                lim = (a.width + b.width) / 2 + 1e-6
                return _seg_seg_dist(a.start, a.end, b.start, b.end) <= lim
            if ka == "t" and kb == "v":
                lim = a.width / 2 + b.size / 2 + 1e-6
                return _pt_seg(b.at, a) <= lim
            if ka == "t" and kb == "p":
                if not pad_on_layer(b, a.layer):
                    return False
                lim = a.width / 2 + _pad_radius(b) + 1e-6
                return _pt_seg(b.at, a) <= lim
            if ka == "v" and kb == "p":
                lim = a.size / 2 + _pad_radius(b) + 1e-6
                return math.dist(a.at, b.at) <= lim
            if ka == "v" and kb == "v":
                lim = (a.size + b.size) / 2 + 1e-6
                return math.dist(a.at, b.at) <= lim
            if ka == "p" and kb == "p":
                shared = any(pad_on_layer(a, L) and pad_on_layer(b, L)
                             for L in board.layers_cu)
                lim = _pad_radius(a) + _pad_radius(b) + 1e-6
                return shared and math.dist(a.at, b.at) <= lim
            # anything vs a copper pour of the same net: it is connected
            # if it actually sits on the fill. This is how ground and
            # power nets close on a real board — a pad on its pour is
            # routed, not "open".
            if kb == "z":
                if ka == "t":
                    return a.layer == b.layer and _seg_touches_poly(
                        a.start, a.end, b.polygon, a.width / 2)
                if ka == "v":
                    return _point_or_near(b.polygon, a.at, a.size / 2)
                if ka == "p":
                    return pad_on_layer(a, b.layer) and _point_or_near(
                        b.polygon, a.at, _pad_radius(a))
            if ka == "z" and kb == "z":
                return a.layer == b.layer and _polys_overlap(
                    a.polygon, b.polygon)
            return False

        def _pt_seg(p, t: Track) -> float:
            return _seg_seg_dist(p, p, t.start, t.end)

        n = len(items)
        if n <= 40:
            pairs = ((i, j) for i in range(n) for j in range(i + 1, n))
        else:
            grid = _Grid(2.0)
            for idx, (k, o) in enumerate(items):
                grid.insert(idx, _conn_item_bbox(k, o))
            pairs = grid.candidate_pairs()
        for i, j in pairs:
            ka, a = items[i]
            kb, b = items[j]
            if touches(ka, a, kb, b) or touches(kb, b, ka, a):
                union(i, j)

        roots = {find(i) for i in range(n)}
        islands = len(roots)
        # which pads sit alone (no track touches them)?
        island_of = [find(i) for i in range(n)]
        pads_idx = [i for i, (k, _o) in enumerate(items) if k == "p"]
        lonely = []
        for i in pads_idx:
            mates = [j for j in range(n) if island_of[j] == island_of[i]]
            if all(items[j][0] == "p" and j == i for j in mates):
                p = items[i][1]
                lonely.append(f"{p.ref}.{p.name}")
        out.append({
            "net": net_name, "net_id": net_id,
            "tracks": len(tracks), "vias": len(vias), "pads": len(pads),
            "zones": len(zones),
            "islands": islands,
            "routed": islands == 1,
            "unconnected_pads": lonely,
            "total_track_mm": round(sum(t.length for t in tracks), 3),
        })
    return out


# ---------------------------------------------------------------------------
# clearance
# ---------------------------------------------------------------------------

def clearance(board: Board, min_clearance: float = CLEARANCE_DEFAULT
              ) -> list[dict]:
    """Copper-to-copper spacing between DIFFERENT nets, per layer.
    Exact for track pairs; pads enter with their conservative radius."""
    findings = []

    tracks = board.tracks
    pads = board.pads
    nt = len(tracks)
    # one grid over tracks (0..nt-1) and pads (nt..), each inflated by the
    # rule plus its own half-width/radius, so any pair that could violate
    # shares a cell. track-track and track-pad are emitted (pad-pad is not
    # a clearance the reviewer claimed, so it stays out).
    cell = max(1.0, min_clearance * 4)
    grid = _Grid(cell)
    for i, t in enumerate(tracks):
        r = t.width / 2 + min_clearance + 1e-4
        grid.insert(i, (min(t.start[0], t.end[0]) - r,
                        min(t.start[1], t.end[1]) - r,
                        max(t.start[0], t.end[0]) + r,
                        max(t.start[1], t.end[1]) + r))
    for k, p in enumerate(pads):
        r = _pad_radius(p) + min_clearance + 1e-4
        grid.insert(nt + k, (p.at[0] - r, p.at[1] - r,
                             p.at[0] + r, p.at[1] + r))

    for i, j in grid.candidate_pairs():
        a_track = i < nt
        b_track = j < nt
        if a_track and b_track:
            a, b = tracks[i], tracks[j]
            if a.net == b.net or a.layer != b.layer:
                continue
            d = _seg_seg_dist(a.start, a.end, b.start, b.end) \
                - a.width / 2 - b.width / 2
            if d < min_clearance:
                mid = ((a.start[0] + a.end[0] + b.start[0] + b.end[0]) / 4,
                       (a.start[1] + a.end[1] + b.start[1] + b.end[1]) / 4)
                findings.append({
                    "kind": "track-track",
                    "a": board.net_name(a.net), "b": board.net_name(b.net),
                    "layer": a.layer,
                    "clearance_mm": round(max(d, 0.0), 4),
                    "required_mm": min_clearance,
                    "near": [round(mid[0], 2), round(mid[1], 2)],
                })
        elif a_track != b_track:
            t = tracks[i] if a_track else tracks[j]
            p = pads[(j - nt) if a_track else (i - nt)]
            if p.net == t.net or not pad_on_layer(p, t.layer):
                continue
            d = _seg_pad_dist(t.start, t.end, p) - t.width / 2
            if d < min_clearance:
                findings.append({
                    "kind": "track-pad",
                    "a": board.net_name(t.net),
                    "b": f"{board.net_name(p.net)} (pad {p.ref}.{p.name})",
                    "layer": t.layer,
                    "clearance_mm": round(max(d, 0.0), 4),
                    "required_mm": min_clearance,
                    "near": [round(p.at[0], 2), round(p.at[1], 2)],
                })

    # copper pours: other-net copper closer than the rule to a pour's
    # boundary. Measured to the fill EDGE (not "is it inside"), because a
    # DRC-clean fill is cut back from foreign copper by exactly the gap —
    # so a correctly filled board yields no findings, and only genuinely
    # tight copper flags. bbox-pruned so a 2000-vertex ground plane does
    # not cost O(tracks x vertices) against the whole board.
    findings += _zone_clearance(board, min_clearance)

    findings.sort(key=lambda f: f["clearance_mm"])
    return findings


def _zone_clearance(board: Board, min_clearance: float) -> list[dict]:
    out: list[dict] = []
    for z in board.zones:
        zb = z.bbox()
        for t in board.tracks:
            if t.net == z.net or t.layer != z.layer:
                continue
            tb = (min(t.start[0], t.end[0]), min(t.start[1], t.end[1]),
                  max(t.start[0], t.end[0]), max(t.start[1], t.end[1]))
            if _bbox_far(tb, zb, min_clearance + t.width):
                continue
            best = float("inf")
            poly = z.polygon
            for i in range(len(poly)):
                a, b = poly[i], poly[(i + 1) % len(poly)]
                best = min(best, _seg_seg_dist(t.start, t.end, a, b))
                if best <= 0:
                    break
            d = best - t.width / 2
            if d < min_clearance:
                mid = ((t.start[0] + t.end[0]) / 2,
                       (t.start[1] + t.end[1]) / 2)
                out.append({
                    "kind": "track-zone",
                    "a": board.net_name(t.net),
                    "b": f"{board.net_name(z.net)} (pour)",
                    "layer": z.layer,
                    "clearance_mm": round(max(d, 0.0), 4),
                    "required_mm": min_clearance,
                    "near": [round(mid[0], 2), round(mid[1], 2)],
                })
        for p in board.pads:
            if p.net == z.net or not pad_on_layer(p, z.layer):
                continue
            pr = _pad_radius(p)
            pb = (p.at[0] - pr, p.at[1] - pr, p.at[0] + pr, p.at[1] + pr)
            if _bbox_far(pb, zb, min_clearance):
                continue
            d = _pt_poly_edge_dist(p.at, z.polygon) - pr
            if d < min_clearance:
                out.append({
                    "kind": "pad-zone",
                    "a": f"{board.net_name(p.net)} (pad {p.ref}.{p.name})",
                    "b": f"{board.net_name(z.net)} (pour)",
                    "layer": z.layer,
                    "clearance_mm": round(max(d, 0.0), 4),
                    "required_mm": min_clearance,
                    "near": [round(p.at[0], 2), round(p.at[1], 2)],
                })
    return out


# ---------------------------------------------------------------------------
# current capacity (IPC-2221)
# ---------------------------------------------------------------------------

def current_capacity(board: Board, dt_c: float = DT_DEFAULT) -> list[dict]:
    """Max continuous current per net at a given temperature rise,
    from IPC-2221's external-layer curve:

        I = 0.048 * dT^0.44 * A^0.725      (A in mil^2)

    Computed at the net's NARROWEST track, because that is where it
    heats. The formula is the standard for external layers; internal
    layers halve it (k=0.024) and the report says which was used.
    """
    out = []
    mil = 0.0254                              # mm per mil
    for net_id, net_name in sorted(board.nets.items()):
        if net_id == 0:
            continue
        tracks, _v, _p = board.items_of_net(net_id)
        if not tracks:
            continue
        wmin = min(t.width for t in tracks)
        internal = all(t.layer not in ("F.Cu", "B.Cu") for t in tracks)
        k = 0.024 if internal else 0.048
        area_mil2 = (wmin / mil) * (board.copper_thickness_mm / mil)
        i_max = k * (dt_c ** 0.44) * (area_mil2 ** 0.725)
        out.append({
            "net": net_name,
            "min_width_mm": round(wmin, 3),
            "copper_um": round(board.copper_thickness_mm * 1000, 1),
            "copper_source": ("stackup" if board.copper_from_stackup
                              else "assumed 1 oz"),
            "layer_model": "internal" if internal else "external",
            "dt_c": dt_c,
            "i_max_a": round(i_max, 3),
            "note": "IPC-2221, at the net's narrowest track",
        })
    return out


# ---------------------------------------------------------------------------
# differential pairs
# ---------------------------------------------------------------------------

_PAIR_SUFFIXES = [("_P", "_N"), ("_p", "_n"), ("+", "-"), ("P", "N")]


def diff_pairs(board: Board) -> list[dict]:
    """Pairs found by net name; then width equality and length skew
    measured. Length skew converts to time as ~6.6 ps/mm (FR4)."""
    names = {name: nid for nid, name in board.nets.items()}
    seen: set[frozenset] = set()
    out = []
    for name, nid in sorted(names.items()):
        for sp, sn in _PAIR_SUFFIXES:
            if name.endswith(sp):
                base = name[: -len(sp)]
                mate = base + sn
                # dedupe by the PAIR, not the suffix rule: "USB_P" ends
                # with both "_P" and "P", and reporting the same two nets
                # twice is a bug, not thoroughness
                key = frozenset((name, mate))
                if mate in names and mate != name and key not in seen:
                    seen.add(key)
                    tp, _vp, _pp = board.items_of_net(nid)
                    tn, _vn, _pn = board.items_of_net(names[mate])
                    if not tp or not tn:
                        continue
                    lp = sum(t.length for t in tp)
                    ln = sum(t.length for t in tn)
                    wp = {round(t.width, 3) for t in tp}
                    wn = {round(t.width, 3) for t in tn}
                    skew = abs(lp - ln)
                    out.append({
                        "pair": f"{name} / {mate}",
                        "length_mm": [round(lp, 3), round(ln, 3)],
                        "skew_mm": round(skew, 3),
                        "skew_ps_fr4": round(skew * 6.6, 1),
                        "widths_mm": sorted(wp | wn),
                        "width_matched": wp == wn and len(wp) == 1,
                    })
    return out


# ---------------------------------------------------------------------------
# impedance (single-ended microstrip estimate)
# ---------------------------------------------------------------------------

def microstrip_z0(width_mm: float, height_mm: float, er: float = 4.5,
                  t_mm: float = 0.035) -> float:
    """IPC-2141 microstrip estimate. An ESTIMATE: field solvers exist
    for a reason, and the stackup must be the real one."""
    w, h, t = width_mm, height_mm, t_mm
    if w <= 0 or h <= 0:
        raise ValueError("width and height must be positive")
    return (87.0 / math.sqrt(er + 1.41)) * math.log(
        5.98 * h / (0.8 * w + t))
