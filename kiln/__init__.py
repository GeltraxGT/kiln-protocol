"""Kiln Protocol — batch firing vs continuous processing (simulation).

All constants are invented; see :mod:`kiln.core` for the stated model.
"""

from kiln.core import (
    AMBIENT_C,
    CLAYS,
    CONE6_C,
    C_PER_CONE,
    TUNNEL_PIECES_PER_DAY,
    TUNNEL_SHARING,
    FiringCurve,
    Outcome,
    Piece,
    Segment,
    curve_careful,
    curve_rush,
    curve_standard,
    evaluate_piece,
    generate_pieces,
    pack_loads,
    simulate_batch,
    simulate_continuous,
)

__all__ = [
    "AMBIENT_C",
    "CLAYS",
    "CONE6_C",
    "C_PER_CONE",
    "TUNNEL_PIECES_PER_DAY",
    "TUNNEL_SHARING",
    "FiringCurve",
    "Outcome",
    "Piece",
    "Segment",
    "curve_careful",
    "curve_rush",
    "curve_standard",
    "evaluate_piece",
    "generate_pieces",
    "pack_loads",
    "simulate_batch",
    "simulate_continuous",
]
