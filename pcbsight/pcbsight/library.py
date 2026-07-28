"""A small library of real component footprints, so a design is built
from parts that exist and can be soldered — not from invented pads.

A footprint is a land pattern in LOCAL millimetres (origin at the part
centre); the design composes it into world coordinates through the
part's placement, exactly the way pcbsight reads a .kicad_pcb back.

HONESTY: these land patterns are nominal (close to IPC / the part
datasheet, good enough to route and to look right), NOT signed-off fab
data. Before a real order, the pad geometry of each footprint should be
checked against the manufacturer's recommended pattern — ideally by
importing the KiCad standard footprint for that exact part. They are
enough to prove the pipeline and to place/route the board.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PadDef:
    name: str                       # "1", "2", "VBUS", "GND", ...
    at: tuple[float, float]         # LOCAL mm, part centre = origin
    size: tuple[float, float]
    shape: str = "roundrect"        # rect | roundrect | circle | oval
    through: bool = False
    layers: tuple[str, ...] = ("F.Cu",)


@dataclass
class Footprint:
    name: str                       # "R_0402", "IC_SOP8", ...
    pads: list[PadDef]
    courtyard: tuple[float, float] = (0.0, 0.0)   # w, h for the body box
    description: str = ""

    def pin_names(self) -> list[str]:
        return [p.name for p in self.pads]


def _smd(name, x, y, w, h, shape="roundrect") -> PadDef:
    return PadDef(name=name, at=(x, y), size=(w, h), shape=shape)


# ---------------------------------------------------------------------------
# passives — two-terminal chip parts
# ---------------------------------------------------------------------------

def _chip(name, pad_w, pad_h, dx, court) -> Footprint:
    return Footprint(name, [_smd("1", -dx, 0, pad_w, pad_h),
                            _smd("2", +dx, 0, pad_w, pad_h)],
                     courtyard=court, description="2-terminal chip")


R_0402 = _chip("R_0402", 0.6, 0.5, 0.51, (1.5, 0.8))
C_0402 = _chip("C_0402", 0.6, 0.5, 0.51, (1.5, 0.8))
R_0603 = _chip("R_0603", 0.9, 0.8, 0.85, (2.0, 1.2))
C_0603 = _chip("C_0603", 0.9, 0.8, 0.85, (2.0, 1.2))

# an LED is a chip part with a polarity: pad 1 = anode, pad 2 = cathode
LED_0603 = Footprint("LED_0603",
                     [_smd("A", -0.85, 0, 0.9, 0.8),
                      _smd("K", +0.85, 0, 0.9, 0.8)],
                     courtyard=(2.0, 1.2), description="LED, A=anode K=cathode")


# ---------------------------------------------------------------------------
# SOT-23-5 — for a small LDO (XC6206 / TLV70033 class)
#   1,2,3 on the bottom edge, 4,5 on the top edge, 0.95 mm pitch
# ---------------------------------------------------------------------------

SOT23_5 = Footprint("SOT23_5", [
    _smd("1", -0.95, 1.1, 0.6, 1.0),
    _smd("2", 0.0, 1.1, 0.6, 1.0),
    _smd("3", 0.95, 1.1, 0.6, 1.0),
    _smd("4", 0.95, -1.1, 0.6, 1.0),
    _smd("5", -0.95, -1.1, 0.6, 1.0),
], courtyard=(3.0, 3.0), description="SOT-23-5")


# ---------------------------------------------------------------------------
# SOP-8 / SOIC-8 — for the TP4056 charger
#   pitch 1.27, row spacing 5.4 (pad centres), pads 0.6 x 1.55
# ---------------------------------------------------------------------------

def _dual_row(n_side, pitch, row_dx, pad_w, pad_h, court) -> Footprint:
    pads = []
    y0 = (n_side - 1) * pitch / 2
    for i in range(n_side):                      # left column, top->bottom
        pads.append(_smd(str(i + 1), -row_dx, y0 - i * pitch, pad_w, pad_h))
    for i in range(n_side):                      # right column, bottom->top
        pads.append(_smd(str(n_side + i + 1), row_dx,
                         -y0 + i * pitch, pad_w, pad_h))
    return Footprint("", pads, courtyard=court)


def _sop8() -> Footprint:
    # pads run OUTWARD (wide in x), narrow in y (< pitch) so they don't
    # overlap and leave clean escape corridors between pins
    fp = _dual_row(4, 1.27, 2.7, 1.5, 0.55, (7.0, 5.5))
    fp.name = "IC_SOP8"
    fp.description = "SOP-8 / SOIC-8"
    return fp


IC_SOP8 = _sop8()


# ---------------------------------------------------------------------------
# USB-C receptacle, power-only 6-pin (charge input)
#   VBUS x2, GND x2, CC1, CC2 + four board-mount/shield tabs (net SHIELD)
# ---------------------------------------------------------------------------

# 0.5 mm pitch signal row (pads 0.3 wide -> 0.2 mm gaps), shield tabs
# outside. Order across the row: GND VBUS CC1 CC2 VBUS GND.
USB_C_6 = Footprint("USB_C_6", [
    _smd("GND", -1.25, 0.0, 0.3, 1.3),
    _smd("VBUS", -0.75, 0.0, 0.3, 1.3),
    _smd("CC1", -0.25, 0.0, 0.3, 1.3),
    _smd("CC2", 0.25, 0.0, 0.3, 1.3),
    _smd("VBUS2", 0.75, 0.0, 0.3, 1.3),
    _smd("GND2", 1.25, 0.0, 0.3, 1.3),
    # mechanical shield tabs, tied to GND in the design
    _smd("S1", -3.2, 0.9, 1.0, 1.8, "rect"),
    _smd("S2", 3.2, 0.9, 1.0, 1.8, "rect"),
    _smd("S3", -3.2, -0.9, 1.0, 1.8, "rect"),
    _smd("S4", 3.2, -0.9, 1.0, 1.8, "rect"),
], courtyard=(7.0, 4.5), description="USB-C 6P power/charge receptacle")


# ---------------------------------------------------------------------------
# generic 2-pad block — LiPo battery pads, antenna solder point, etc.
# ---------------------------------------------------------------------------

BAT_2 = Footprint("BAT_2", [
    _smd("+", -1.6, 0, 1.6, 2.2, "rect"),
    _smd("-", 1.6, 0, 1.6, 2.2, "rect"),
], courtyard=(5.0, 3.0), description="2-pad battery / wire land")

# antenna solder pad + a keepout note (RF handled as a reference block)
ANT_1 = Footprint("ANT_1", [_smd("RF", 0, 0, 1.5, 1.5, "rect")],
                  courtyard=(2.5, 2.5), description="helical antenna pad")

# single flat SMD test / programming pad (SWD)
TESTPAD = Footprint("TESTPAD", [_smd("1", 0, 0, 1.5, 1.5, "rect")],
                    courtyard=(2.0, 2.0), description="single SMD test/programming pad")


# ---------------------------------------------------------------------------
# a row of SMD test / programming pads (1xN, 2.0 mm pitch)
# ---------------------------------------------------------------------------

def test_row(names, pitch=2.0) -> Footprint:
    n = len(names)
    x0 = -(n - 1) * pitch / 2
    pads = [_smd(nm, x0 + i * pitch, 0, 1.2, 2.0, "rect")
            for i, nm in enumerate(names)]
    return Footprint("TEST_%d" % n, pads, courtyard=(n * pitch, 2.6),
                     description="SMD test/programming pads")


# ---------------------------------------------------------------------------
# MCU — TSSOP-20 (STM32G030F6P6 class), 0.65 mm pitch
# ---------------------------------------------------------------------------

def _tssop20() -> Footprint:
    fp = _dual_row(10, 0.65, 3.0, 1.2, 0.38, (7.6, 7.5))
    fp.name = "MCU_TSSOP20"
    fp.description = "TSSOP-20, 0.65 mm (STM32G030F6 class)"
    return fp


MCU_TSSOP20 = _tssop20()


# ---------------------------------------------------------------------------
# through-hole headers / connectors — the coarse, easy-to-route stuff
# ---------------------------------------------------------------------------

def _th(name, x, y, dia=1.6) -> PadDef:
    return PadDef(name=name, at=(x, y), size=(dia, dia), shape="circle",
                  through=True, layers=("*.Cu",))


# CC1101 radio module: an 8-pin header (2 x 4, 2.54 mm). The RF, matching
# and antenna live ON the module, so the board only wires these pins.
MOD_CC1101 = Footprint("MOD_CC1101", [
    _th("GND", -3.81, -1.27), _th("VCC", -1.27, -1.27),
    _th("GDO0", 1.27, -1.27), _th("CSN", 3.81, -1.27),
    _th("SCK", -3.81, 1.27), _th("MOSI", -1.27, 1.27),
    _th("MISO", 1.27, 1.27), _th("GDO2", 3.81, 1.27),
], courtyard=(10.0, 6.0), description="CC1101 433 MHz module, 2x4 header")

# JST-PH 2.0 battery connector — the LiPo unplugs here (swappable)
BATCONN = Footprint("BATCONN", [
    _th("+", -1.0, 0), _th("-", 1.0, 0),
], courtyard=(6.0, 4.5), description="JST-PH 2.0 battery (unpluggable)")

# tactile push button, SMD, two terminals
SW_TACT = Footprint("SW_TACT", [
    _smd("1", -2.2, 0, 1.2, 1.5, "rect"),
    _smd("2", 2.2, 0, 1.2, 1.5, "rect"),
], courtyard=(5.0, 3.2), description="SMD tactile button")


# 0402 inductor (same land as the 0402 chips) — RF matching network
L_0402 = _chip("L_0402", 0.6, 0.5, 0.51, (1.5, 0.8))

# CC1101 bare chip, QFN-20 4x4 + exposed pad "21". Geometry approximate (the
# KiCad flow routes on the REAL footprint); only the pad NAMES matter here.
def _qfn20():
    pads, p, d = [], 0.5, 2.15
    for i in range(5):                                  # 1-5 left
        pads.append(_smd(str(1 + i), -d, 1.0 - i*p, 0.25, 0.30, "rect"))
    for i in range(5):                                  # 6-10 bottom
        pads.append(_smd(str(6 + i), -1.0 + i*p, -d, 0.30, 0.25, "rect"))
    for i in range(5):                                  # 11-15 right
        pads.append(_smd(str(11 + i), d, -1.0 + i*p, 0.25, 0.30, "rect"))
    for i in range(5):                                  # 16-20 top
        pads.append(_smd(str(16 + i), 1.0 - i*p, d, 0.30, 0.25, "rect"))
    pads.append(_smd("21", 0, 0, 2.5, 2.5, "rect"))     # exposed pad = GND
    return Footprint("QFN20_CC", pads, courtyard=(4.6, 4.6),
                     description="CC1101 QFN-20 4x4 (EP=21)")
QFN20_CC = _qfn20()

# 26 MHz crystal, 3225 4-pad (terminals 1 & 3, case-GND 2 & 4)
XTAL_3225 = Footprint("XTAL_3225", [
    _smd("1", -1.1,  0.85, 1.2, 1.0, "rect"), _smd("2", 1.1,  0.85, 1.2, 1.0, "rect"),
    _smd("3",  1.1, -0.85, 1.2, 1.0, "rect"), _smd("4", -1.1, -0.85, 1.2, 1.0, "rect"),
], courtyard=(3.8, 3.0), description="26 MHz 3225 4-pad crystal")

# M2 mounting hole (NPTH). Modelled as a 2.2 mm through "pad" so the router
# keeps clear of the screw barrel; the screw-head/boss keep-out is handled by
# the courtyard (no components sit on it).
MHOLE = Footprint("MHOLE", [_th("1", 0, 0, dia=2.2)],
                  courtyard=(5.0, 5.0), description="M2 mounting hole (NPTH)")

# Schottky small-signal diode, SOD-323 (BAT54 class). Pad 1 = cathode (band).
D_SOD323 = Footprint("D_SOD323", [
    _smd("K", -0.85, 0, 0.5, 0.55),
    _smd("A", 0.85, 0, 0.5, 0.55),
], courtyard=(2.4, 1.1), description="Schottky diode SOD-323, K=cathode A=anode")

# a convenient registry by name
REGISTRY: dict[str, Footprint] = {
    fp.name: fp for fp in (R_0402, C_0402, R_0603, C_0603, LED_0603,
                           SOT23_5, IC_SOP8, USB_C_6, BAT_2, ANT_1,
                           MCU_TSSOP20, MOD_CC1101, BATCONN, SW_TACT, TESTPAD,
                           MHOLE, L_0402, QFN20_CC, XTAL_3225, D_SOD323)
}


def get(name: str) -> Footprint:
    if name not in REGISTRY:
        raise KeyError(f"no footprint '{name}' in the library "
                       f"(have: {', '.join(sorted(REGISTRY))})")
    return REGISTRY[name]
