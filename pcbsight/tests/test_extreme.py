"""Extreme tests: the frontier of what pcbsight can READ.

Real KiCad boards are not the tidy straight-segment boards the examples
generate. They have copper pours (the ground plane is how half the nets
close), arc routing, a real stackup, unicode net names, and thousands of
segments. Each test here pins a ground truth for one of those, or an
adversarial input the parser must survive, or a scale the O(n^2) checks
must not choke on.
"""

import math
import time
from pathlib import Path

import pytest

from pcbsight import analyze, parse_board
from pcbsight.board import Board, pad_on_layer
from pcbsight.checks import _seg_seg_dist, clearance, connectivity
from pcbsight.errors import BadBoardError


def _write(tmp_path, name, text) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _net_conn(rep_or_board, net):
    conn = (rep_or_board["connectivity"] if isinstance(rep_or_board, dict)
            else connectivity(rep_or_board))
    return next((n for n in conn if n["net"] == net), None)


# ===========================================================================
# ZONES / copper pours — the headline: a pad on its net's pour is routed
# ===========================================================================

_POUR = """(kicad_pcb
  (net 0 "")
  (net 2 "GND")
  (footprint "x:P1" (at 2 2 0)
    (property "Reference" "P1" (at 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 2 "GND")))
  (footprint "x:P2" (at 18 18 0)
    (property "Reference" "P2" (at 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 2 "GND")))
  {zone}
)
"""

_ZONE = """(zone (net 2) (net_name "GND") (layer "F.Cu")
    (filled_polygon (layer "F.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 20) (xy 0 20))))"""


def test_pour_closes_a_net_with_no_track(tmp_path):
    """Two GND pads, no track between them, but a fill covers both: the
    net is routed. This is the case the tool used to get WRONG (it read
    as open) and the reason to read zones at all."""
    with_pour = parse_board(_write(tmp_path, "p.kicad_pcb",
                                   _POUR.format(zone=_ZONE)))
    gnd = _net_conn(with_pour, "GND")
    assert gnd["zones"] == 1
    assert gnd["islands"] == 1 and gnd["routed"] is True
    assert gnd["unconnected_pads"] == []


def test_without_the_pour_the_same_board_is_open(tmp_path):
    """The control: strip the zone and the very same two pads are an open
    net. Proves the fill — not luck — is what closed it."""
    no_pour = parse_board(_write(tmp_path, "np.kicad_pcb",
                                 _POUR.format(zone="")))
    gnd = _net_conn(no_pour, "GND")
    assert gnd["islands"] == 2 and gnd["routed"] is False
    rep = analyze(no_pour)
    assert rep["status"] == "failed"


def test_pour_does_not_swallow_a_foreign_net(tmp_path):
    """A SIG pad sitting on top of the GND pour must NOT become part of
    GND. A pour connects its OWN net, nothing else."""
    board_txt = _POUR.format(zone=_ZONE).replace(
        "  (zone",
        '  (net 3 "SIG")\n'
        '  (footprint "x:P3" (at 10 10 0)\n'
        '    (property "Reference" "P3" (at 0 0))\n'
        '    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")'
        ' (net 3 "SIG")))\n'
        "  (zone", 1)
    b = parse_board(_write(tmp_path, "s.kicad_pcb", board_txt))
    gnd, sig = _net_conn(b, "GND"), _net_conn(b, "SIG")
    assert gnd["islands"] == 1                       # pour still whole
    assert sig["pads"] == 1 and sig["zones"] == 0    # SIG got no pour
    assert "P3.1" in sig["unconnected_pads"]         # and it is alone


def test_zone_clearance_flags_a_close_foreign_track(tmp_path):
    """A SIG track running 0.15 mm from the GND pour edge is a finding."""
    extra = ('  (net 3 "SIG")\n'
             '  (segment (start 20.25 5) (end 20.25 15) (width 0.2)'
             ' (layer "F.Cu") (net 3))\n  (zone')
    txt = _POUR.format(zone=_ZONE).replace("  (zone", extra, 1)
    findings = clearance(parse_board(_write(tmp_path, "zc.kicad_pcb", txt)))
    zf = [f for f in findings if f["kind"] == "track-zone"]
    assert zf, findings
    assert zf[0]["clearance_mm"] == pytest.approx(0.15, abs=0.01)


def test_a_clean_fill_yields_no_zone_finding(tmp_path):
    """The same track pulled back to 0.6 mm from the edge: no finding —
    a DRC-clean pour must stay quiet."""
    extra = ('  (net 3 "SIG")\n'
             '  (segment (start 20.7 5) (end 20.7 15) (width 0.2)'
             ' (layer "F.Cu") (net 3))\n  (zone')
    txt = _POUR.format(zone=_ZONE).replace("  (zone", extra, 1)
    findings = clearance(parse_board(_write(tmp_path, "cf.kicad_pcb", txt)))
    assert [f for f in findings if f["kind"] == "track-zone"] == []


# ===========================================================================
# ARCS — KiCad 7/8 routes in arcs; length must be the arc, not the chord
# ===========================================================================

_ARC = """(kicad_pcb
  (net 5 "A")
  (footprint "x:E1" (at 10 0 0)
    (property "Reference" "E1" (at 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 5 "A")))
  (footprint "x:E2" (at 0 10 0)
    (property "Reference" "E2" (at 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 5 "A")))
  (arc (start 10 0) (mid 7.0710678 7.0710678) (end 0 10)
       (width 0.25) (layer "F.Cu") (net 5))
)
"""


def test_arc_connects_and_length_is_the_arc(tmp_path):
    b = parse_board(_write(tmp_path, "a.kicad_pcb", _ARC))
    assert len(b.arcs) == 1
    assert len(b.tracks) > 4                     # tessellated into chords
    a = _net_conn(b, "A")
    assert a["islands"] == 1 and a["routed"] is True
    quarter = 2 * math.pi * 10 / 4               # 15.708 mm
    assert a["total_track_mm"] == pytest.approx(quarter, rel=0.005)


def test_colinear_arc_degrades_to_a_chord(tmp_path):
    """Three colinear points are a degenerate arc; it must become the
    straight chord, never a divide-by-zero."""
    txt = _ARC.replace("(mid 7.0710678 7.0710678) (end 0 10)",
                       "(mid 5 0) (end 0 0)").replace(
        "(start 10 0)", "(start 10 0)")
    b = parse_board(_write(tmp_path, "col.kicad_pcb", txt))
    assert len(b.arcs) == 1
    # one chord from (10,0) to (0,0): length 10
    total = sum(t.length for t in b.tracks if t.arc)
    assert total == pytest.approx(10.0, abs=1e-6)


def test_gr_arc_outline_grows_the_substrate(tmp_path):
    txt = """(kicad_pcb
  (net 1 "N")
  (gr_arc (start 0 0) (mid 10 10) (end 20 0) (layer "Edge.Cuts"))
  (footprint "x:R" (at 10 2 0)
    (property "Reference" "R1" (at 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "N")))
)
"""
    b = parse_board(_write(tmp_path, "o.kicad_pcb", txt))
    x1, y1, x2, y2 = b.outline_rect()
    assert y2 == pytest.approx(10.0, abs=0.2)    # the arc bulges to y=10
    assert x1 == pytest.approx(0.0, abs=0.2)
    assert x2 == pytest.approx(20.0, abs=0.2)


# ===========================================================================
# STACKUP — real copper weight and dielectric beat an assumed 1 oz
# ===========================================================================

_STACK = """(kicad_pcb
  (net 1 "P")
  (setup
    (stackup
      (layer "F.Cu" (type "copper") (thickness 0.07))
      (layer "dielectric 1" (type "core") (thickness 1.51) (epsilon_r 4.6))
      (layer "B.Cu" (type "copper") (thickness 0.07))))
  (segment (start 0 0) (end 10 0) (width 0.5) (layer "F.Cu") (net 1))
  (footprint "x:R" (at 0 0 0)
    (property "Reference" "R1" (at 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "P")))
)
"""


def test_two_ounce_stackup_is_read(tmp_path):
    b = parse_board(_write(tmp_path, "st.kicad_pcb", _STACK))
    assert b.copper_thickness_mm == pytest.approx(0.07)
    assert b.copper_from_stackup is True
    assert b.board_thickness_mm == pytest.approx(1.51, abs=0.001)
    assert b.dielectric_er == pytest.approx(4.6, abs=0.001)


def test_two_ounce_carries_more_current(tmp_path):
    """2 oz copper carries ~1.65x the current of 1 oz for a given width
    (I ~ area^0.725). The report must reflect the heavier copper."""
    heavy = analyze(parse_board(_write(tmp_path, "st.kicad_pcb", _STACK)))
    light = analyze(parse_board(_write(
        tmp_path, "lt.kicad_pcb",
        _STACK.replace("(thickness 0.07)", "(thickness 0.035)"))))
    ph = next(c for c in heavy["current_capacity"] if c["net"] == "P")
    pl = next(c for c in light["current_capacity"] if c["net"] == "P")
    assert ph["copper_source"] == "stackup"
    assert ph["i_max_a"] / pl["i_max_a"] == pytest.approx(2 ** 0.725, rel=0.02)


def test_older_setup_pcb_thickness(tmp_path):
    txt = _STACK.replace(
        """  (setup
    (stackup
      (layer "F.Cu" (type "copper") (thickness 0.07))
      (layer "dielectric 1" (type "core") (thickness 1.51) (epsilon_r 4.6))
      (layer "B.Cu" (type "copper") (thickness 0.07))))""",
        "  (setup (pcb_thickness 0.8))")
    b = parse_board(_write(tmp_path, "old.kicad_pcb", txt))
    assert b.board_thickness_mm == pytest.approx(0.8)
    assert b.copper_from_stackup is False        # no copper weight given


# ===========================================================================
# PARSER ROBUSTNESS — adversarial input must degrade, never explode
# ===========================================================================

_MIN = ('(kicad_pcb (net 1 "N")\n  (segment (start 0 0) (end 5 0)'
        ' (width 0.25) (layer "F.Cu") (net 1)))\n')


def test_unicode_net_names_round_trip(tmp_path):
    from pcbsight.sexpr import dumps, parse
    txt = _MIN.replace('"N"', '"GND±µΩ"')
    b = parse_board(_write(tmp_path, "u.kicad_pcb", txt))
    assert b.nets[1] == "GND±µΩ"
    # and the editable tree survives a load->dump->load
    tree = parse(txt, "u")
    assert parse(dumps(tree), "rt") == tree


def test_crlf_and_bom(tmp_path):
    p = tmp_path / "w.kicad_pcb"
    p.write_bytes(b"\xef\xbb\xbf" + _MIN.replace("\n", "\r\n").encode())
    b = parse_board(p)
    assert b.nets[1] == "N" and len(b.tracks) == 1


def test_scientific_notation_coords(tmp_path):
    txt = ('(kicad_pcb (net 1 "N")\n  (segment (start 1e1 2e0) (end 3E1 0)'
           ' (width 2.5e-1) (layer "F.Cu") (net 1)))\n')
    b = parse_board(_write(tmp_path, "sci.kicad_pcb", txt))
    t = b.tracks[0]
    assert t.start == (10.0, 2.0) and t.end == (30.0, 0.0)
    assert t.width == pytest.approx(0.25)


def test_escaped_quote_in_a_string(tmp_path):
    txt = _MIN.replace('"N"', '"a\\"b"')
    b = parse_board(_write(tmp_path, "q.kicad_pcb", txt))
    assert b.nets[1] == 'a"b'


def test_deep_nesting_does_not_crash():
    from pcbsight.sexpr import parse
    depth = 300
    txt = "(kicad_pcb " + "(x " * depth + ")" * depth + ")"
    tree = parse(txt, "deep")
    assert tree[0] == "kicad_pcb"


def test_missing_coords_are_skipped_not_fatal(tmp_path):
    txt = ('(kicad_pcb (net 1 "N")\n'
           '  (segment (start 0 0) (width 0.25) (layer "F.Cu") (net 1))\n'
           '  (segment (start 0 0) (end 5 0) (width 0.25)'
           ' (layer "F.Cu") (net 1)))\n')
    b = parse_board(_write(tmp_path, "m.kicad_pcb", txt))
    assert len(b.tracks) == 1                    # the broken one dropped


def test_np_thru_hole_and_zero_sizes_survive(tmp_path):
    txt = ('(kicad_pcb (net 0 "") (net 1 "N")\n'
           '  (segment (start 0 0) (end 5 0) (width 0) (layer "F.Cu")'
           ' (net 1))\n'
           '  (footprint "x:H1" (at 0 0 0)\n'
           '    (property "Reference" "H1" (at 0 0))\n'
           '    (pad "" np_thru_hole circle (at 0 0) (size 0 0)'
           ' (layers "*.Cu") (net 0 ""))))\n')
    b = parse_board(_write(tmp_path, "np.kicad_pcb", txt))
    rep = analyze(b)                             # must not divide by zero
    n = next(c for c in rep["current_capacity"] if c["net"] == "N")
    assert n["i_max_a"] == pytest.approx(0.0, abs=1e-9)


def test_trailing_junk_after_toplevel(tmp_path):
    b = parse_board(_write(tmp_path, "j.kicad_pcb",
                          _MIN.rstrip() + "\n(some junk here) trailing\n"))
    assert len(b.tracks) == 1


def test_empty_and_whitespace_files_are_rejected(tmp_path):
    for name, body in (("e.kicad_pcb", ""), ("ws.kicad_pcb", "   \n\t ")):
        with pytest.raises(BadBoardError):
            parse_board(_write(tmp_path, name, body))


# ===========================================================================
# SCALE + CORRECTNESS — the spatial grid must match brute force, and fast
# ===========================================================================

def _random_board(n, seed) -> Board:
    """A deterministic pseudo-random 2-layer board, built directly (no
    file), for the grid-vs-bruteforce equivalence proof."""
    from pcbsight.board import Track
    b = Board(source=f"rnd{seed}")
    b.nets = {i: f"N{i}" for i in range(1, 9)}
    state = seed
    def rnd():
        nonlocal state
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        return state / 0x7FFFFFFF
    for _ in range(n):
        x, y = rnd() * 40, rnd() * 40
        ang = rnd() * math.tau
        L = 0.5 + rnd() * 3
        b.tracks.append(Track(
            start=(x, y), end=(x + L * math.cos(ang), y + L * math.sin(ang)),
            width=0.15 + rnd() * 0.2,
            layer="F.Cu" if rnd() < 0.5 else "B.Cu",
            net=int(rnd() * 8) + 1))
    return b


def _bruteforce_clearance(board, minc):
    keys = []
    tr = board.tracks
    for i in range(len(tr)):
        for j in range(i + 1, len(tr)):
            a, c = tr[i], tr[j]
            if a.net == c.net or a.layer != c.layer:
                continue
            d = _seg_seg_dist(a.start, a.end, c.start, c.end) \
                - a.width / 2 - c.width / 2
            if d < minc:
                keys.append(round(max(d, 0.0), 4))
    return sorted(keys)


@pytest.mark.parametrize("seed", [1, 7, 42, 99])
def test_grid_clearance_matches_bruteforce(seed):
    """The spatial grid is only allowed to be FASTER, never to change an
    answer. Its findings must equal the O(n^2) reference exactly."""
    b = _random_board(220, seed)
    grid = sorted(f["clearance_mm"] for f in clearance(b, 0.25)
                  if f["kind"] == "track-track")
    assert grid == _bruteforce_clearance(b, 0.25)


def test_large_board_stays_fast():
    """3000 segments used to be ~15 s (O(n^2)); with the grid it is a
    fraction of a second. A generous 8 s bound catches a regression back
    to quadratic without being flaky on a slow machine."""
    b = _random_board(3000, 5)
    t0 = time.time()
    rep = analyze(b, 0.2)
    dt = time.time() - t0
    assert "connectivity" in rep
    assert dt < 8.0, f"analyze took {dt:.1f}s — the grid regressed"


def _chain(b, net, x0, x1, seg=0.5):
    """Append a connected run of touching tracks on one net."""
    from pcbsight.board import Track
    x = x0
    while x < x1 - 1e-9:
        b.tracks.append(Track(start=(x, 0.0), end=(min(x + seg, x1), 0.0),
                              width=0.25, layer="F.Cu", net=net))
        x += seg


def test_connectivity_grid_gets_islands_right():
    """The grid path (n>40) must not drop a genuine touch (which would
    over-count islands) nor invent one (under-count). One long chain of
    100 touching tracks is ONE island; two chains with a gap are TWO."""
    one = Board(source="one", nets={1: "N"})
    _chain(one, 1, 0.0, 50.0)                    # 100 tracks, all touching
    assert len(one.tracks) > 40                  # forces the grid path
    c1 = _net_conn(one, "N")
    assert c1["islands"] == 1 and c1["routed"] is True

    two = Board(source="two", nets={1: "N"})
    _chain(two, 1, 0.0, 25.0)
    _chain(two, 1, 30.0, 55.0)                   # 5 mm gap -> separate
    assert len(two.tracks) > 40
    c2 = _net_conn(two, "N")
    assert c2["islands"] == 2 and c2["routed"] is False
