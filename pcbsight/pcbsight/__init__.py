"""pcbsight — PCB review built exclusively for AI agents.

A layout is judged by eyeballing the copper. But an open net is a
union-find question, a clearance is a segment distance, current capacity
is IPC-2221 arithmetic, and pair skew is a subtraction. So compute them.

    from pcbsight import parse_board, analyze

Beyond review there is an EXPERIMENTAL create side (WIP, no tests yet):
`Design` is an intent API (part/net/place/pour), `ARouter` is a
clearance-correct A* autorouter, and `library` holds real footprints. It
emits a board that the review side then validates.

    from pcbsight import Design, ARouter          # experimental
"""

__version__ = "0.7.0"

from .board import Arc, Board, Pad, Track, Via, Zone, parse_board
from .sexpr import dumps as sexpr_dumps
from .sexpr import load as load_sexpr
from .sexpr import save as save_sexpr
from .checks import (clearance, connectivity, current_capacity, diff_pairs,
                     microstrip_z0)
from .errors import BadArgumentError, BadBoardError, PCBSightError
from .report import analyze, inspect

# --- experimental create side (WIP) ---------------------------------------
from . import library
from .aroute import ARouter
from .design import Component, Design, Pin
from .library import get as get_footprint
from .router import Router

__all__ = [
    "parse_board", "Board", "Track", "Via", "Pad", "Arc", "Zone",
    "load_sexpr", "save_sexpr", "sexpr_dumps",
    "analyze", "inspect", "connectivity", "clearance",
    "current_capacity", "diff_pairs", "microstrip_z0",
    "PCBSightError", "BadBoardError", "BadArgumentError",
    # experimental create side
    "Design", "Component", "Pin", "ARouter", "Router",
    "library", "get_footprint",
]
