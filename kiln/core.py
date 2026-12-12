"""Kiln Protocol core simulation.

SIMULATION ONLY. Every constant in this module is invented for the model;
none of it is measured kiln data and none of it should be used to fire
real ware. The model exists to compare, in miniature, batch firing (one
shared temperature curve for a whole kiln load) against continuous
(tunnel) processing (each piece on its own ideal curve, at a per-piece
overhead).

Model summary (all constants invented, stated here):

* Ambient temperature is 25 C. A firing curve is a sequence of ramp
  segments, each with a signed rate (C/hour), a target temperature, and
  an optional hold at that target.
* Heat work ("cone equivalent") is approximated from peak temperature
  plus hold at peak: cone 6 ~= 1222 C with no hold, roughly +25 C per
  cone in this range, and each minute of hold at peak (up to 120 min)
  adds 0.25 C of effective temperature. Real cones respond to the whole
  time-temperature history; this linearisation is a toy.
* Cracking risk combines two invented mechanisms:
    - steam: wet ware (moisture fraction above ~0.07) ramped fast below
      200 C; thicker ware traps steam worse.
    - quartz inversion: fast heating or cooling through 500-650 C;
      thicker ware and porcelain suffer more. Ramps at or below
      80 C/hour through the band are treated as safe.
  The two risks combine as independent probabilities.
* Quality starts from cone mismatch (within +/-0.5 cone = "mature"),
  is discounted by crack risk, and a cracked piece scores at most 0.1.
* Energy is a proxy, not kilowatt-hours:
  ``loads * duration_hours * (peak_c / 1000) ** 2`` for batch firing.
  Continuous firing pays that proxy per piece, times an overhead
  multiplier, and its throughput is capped by an invented tunnel rate
  of 96 pieces/day, with tunnel heat shared across an invented
  25-piece-equivalent load before the overhead multiplier applies.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

__all__ = [
    "AMBIENT_C",
    "CLAYS",
    "CONE6_C",
    "C_PER_CONE",
    "TUNNEL_PIECES_PER_DAY",
    "TUNNEL_SHARING",
    "Piece",
    "Segment",
    "FiringCurve",
    "Outcome",
    "curve_careful",
    "curve_standard",
    "curve_rush",
    "evaluate_piece",
    "pack_loads",
    "simulate_batch",
    "simulate_continuous",
    "generate_pieces",
]

# --- Invented model constants (simulation only, not measured data) ---
AMBIENT_C = 25.0
CLAYS = frozenset({"earthenware", "stoneware", "porcelain"})
CONE6_C = 1222.0          # peak temperature taken as cone 6, no hold
C_PER_CONE = 25.0         # approximate degrees per cone near cone 6
HOLD_C_PER_MIN = 0.25     # effective-temperature credit per hold minute
HOLD_CREDIT_CAP_MIN = 120.0
STEAM_BAND_C = (AMBIENT_C, 200.0)
QUARTZ_BAND_C = (500.0, 650.0)
DRY_MOISTURE = 0.07       # moisture fraction at/below which steam risk is 0
QUARTZ_SAFE_RATE = 80.0   # C/hour through the quartz band treated as safe
TUNNEL_PIECES_PER_DAY = 96.0  # invented continuous-line rate cap
TUNNEL_SHARING = 25.0  # pieces sharing tunnel heat (invented)
_CLAY_CRACK_FACTOR = {"earthenware": 0.85, "stoneware": 1.0, "porcelain": 1.15}


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


@dataclass(frozen=True)
class Piece:
    """One piece of ware. ``moisture`` is a mass fraction in [0, 1]."""

    id: str
    clay: str
    target_cone: float
    thickness_mm: float
    moisture: float
    footprint_cm2: float
    height_cm: float
    value: float

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("piece id must be a non-empty string")
        if self.clay not in CLAYS:
            raise ValueError(f"clay must be one of {sorted(CLAYS)}, got {self.clay!r}")
        if not (0.0 < self.target_cone <= 14.0):
            raise ValueError(f"target_cone must be in (0, 14], got {self.target_cone}")
        if not (0.0 < self.thickness_mm <= 100.0):
            raise ValueError(f"thickness_mm must be in (0, 100], got {self.thickness_mm}")
        if not (0.0 <= self.moisture <= 1.0):
            raise ValueError(f"moisture must be a fraction in [0, 1], got {self.moisture}")
        if not (self.footprint_cm2 > 0.0):
            raise ValueError(f"footprint_cm2 must be positive, got {self.footprint_cm2}")
        if not (self.height_cm > 0.0):
            raise ValueError(f"height_cm must be positive, got {self.height_cm}")
        if not (self.value >= 0.0):
            raise ValueError(f"value must be non-negative, got {self.value}")


@dataclass(frozen=True)
class Segment:
    """One ramp: signed rate (negative = cooling), target, optional hold."""

    rate_c_per_hour: float
    target_c: float
    hold_min: float = 0.0

    def __post_init__(self) -> None:
        if self.rate_c_per_hour == 0.0:
            raise ValueError("rate_c_per_hour must be non-zero (sign gives direction)")
        if not (0.0 <= self.target_c <= 1400.0):
            raise ValueError(f"target_c must be in [0, 1400], got {self.target_c}")
        if self.hold_min < 0.0:
            raise ValueError(f"hold_min must be non-negative, got {self.hold_min}")


@dataclass(frozen=True)
class FiringCurve:
    name: str
    segments: tuple[Segment, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("curve name must be a non-empty string")
        segments = tuple(self.segments)
        if not segments:
            raise ValueError("a firing curve needs at least one segment")
        if not all(isinstance(s, Segment) for s in segments):
            raise ValueError("segments must be Segment instances")
        object.__setattr__(self, "segments", segments)

    def peak_c(self) -> float:
        return max(s.target_c for s in self.segments)

    def duration_hours(self) -> float:
        """Ramp time from 25 C ambient through every segment, plus holds."""
        total = 0.0
        current = AMBIENT_C
        for seg in self.segments:
            total += abs(seg.target_c - current) / abs(seg.rate_c_per_hour)
            total += seg.hold_min / 60.0
            current = seg.target_c
        return total

    def heat_work_cone(self) -> float:
        """Cone equivalent from peak + hold at peak (invented linear model).

        Cone 6 ~= 1222 C with no hold; +25 C per cone; each hold minute
        at peak (capped at 120) adds 0.25 C of effective temperature.
        Monotonic in both peak temperature and hold time.
        """
        peak = self.peak_c()
        hold_at_peak = sum(
            s.hold_min for s in self.segments if abs(s.target_c - peak) < 1e-9
        )
        effective_c = peak + HOLD_C_PER_MIN * min(hold_at_peak, HOLD_CREDIT_CAP_MIN)
        return 6.0 + (effective_c - CONE6_C) / C_PER_CONE

    def max_ramp_between(self, lo_c: float, hi_c: float) -> float:
        """Max |rate| among segments whose temperature span crosses a band.

        Heating and cooling segments both count. Returns 0.0 when no
        segment crosses the band.
        """
        if not lo_c < hi_c:
            raise ValueError(f"band must satisfy lo_c < hi_c, got ({lo_c}, {hi_c})")
        best = 0.0
        current = AMBIENT_C
        for seg in self.segments:
            span_lo, span_hi = sorted((current, seg.target_c))
            if span_hi > lo_c and span_lo < hi_c and span_hi > span_lo:
                best = max(best, abs(seg.rate_c_per_hour))
            current = seg.target_c
        return best


def curve_careful() -> FiringCurve:
    """Slow through the steam and quartz bands, hold at peak, slow cool.

    Peak 1215 C + 20 min hold ~= cone 5.9 in this model.
    """
    return FiringCurve(
        "careful",
        (
            Segment(60.0, 120.0, hold_min=30.0),   # gentle drying
            Segment(60.0, 200.0),
            Segment(80.0, 500.0),
            Segment(50.0, 650.0),                  # slow through quartz band
            Segment(100.0, 1000.0),
            Segment(60.0, 1215.0, hold_min=20.0),  # peak + soak
            Segment(-60.0, 650.0),
            Segment(-50.0, 500.0),                 # slow cool through quartz
            Segment(-80.0, 100.0),
        ),
    )


def curve_standard() -> FiringCurve:
    """A middling production curve. Peak 1222 C + 10 min hold ~= cone 6.1."""
    return FiringCurve(
        "standard",
        (
            Segment(120.0, 200.0),
            Segment(150.0, 500.0),
            Segment(120.0, 650.0),
            Segment(150.0, 1000.0),
            Segment(100.0, 1222.0, hold_min=10.0),
            Segment(-120.0, 650.0),
            Segment(-100.0, 500.0),
            Segment(-150.0, 100.0),
        ),
    )


def curve_rush() -> FiringCurve:
    """Fast ramps, no hold, fast cool. Peak 1230 C, no hold ~= cone 6.3."""
    return FiringCurve(
        "rush",
        (
            Segment(300.0, 200.0),
            Segment(300.0, 650.0),
            Segment(250.0, 1000.0),
            Segment(200.0, 1230.0),
            Segment(-300.0, 500.0),
            Segment(-250.0, 100.0),
        ),
    )


@dataclass(frozen=True)
class Outcome:
    piece_id: str
    maturity: str  # "under" | "mature" | "over"
    quality: float  # 0..1
    cracked: bool
    crack_risk: float  # 0..1
    defects: tuple[str, ...] = field(default_factory=tuple)


def _steam_risk(piece: Piece, curve: FiringCurve) -> float:
    excess_moisture = max(0.0, piece.moisture - DRY_MOISTURE)
    if excess_moisture == 0.0:
        return 0.0
    # Steam only threatens on the way up; cooling below 200 C is harmless.
    ramp = 0.0
    current = AMBIENT_C
    for seg in curve.segments:
        if seg.rate_c_per_hour > 0 and current < STEAM_BAND_C[1] and seg.target_c > current:
            ramp = max(ramp, seg.rate_c_per_hour)
        current = seg.target_c
    thickness_factor = 0.8 + piece.thickness_mm / 40.0
    return _clamp01(excess_moisture * 3.0 * (ramp / 150.0) * thickness_factor)


def _quartz_risk(piece: Piece, curve: FiringCurve) -> float:
    ramp = curve.max_ramp_between(*QUARTZ_BAND_C)
    excess_rate = max(0.0, ramp - QUARTZ_SAFE_RATE) / 240.0
    if excess_rate == 0.0:
        return 0.0
    thickness_factor = 0.6 + piece.thickness_mm / 20.0
    clay_factor = _CLAY_CRACK_FACTOR[piece.clay]
    return _clamp01(0.4 * excess_rate * thickness_factor * clay_factor)


def evaluate_piece(
    piece: Piece, curve: FiringCurve, rng: random.Random | None = None
) -> Outcome:
    """Score one piece on one curve.

    Deterministic given ``rng`` (exactly one draw is consumed). Without
    an rng, expected quality is reported and ``cracked`` is the
    threshold rule ``crack_risk >= 0.5``.
    """
    cone_diff = curve.heat_work_cone() - piece.target_cone
    if cone_diff < -0.5:
        maturity = "under"
    elif cone_diff > 0.5:
        maturity = "over"
    else:
        maturity = "mature"

    defects: list[str] = []
    if maturity == "under":
        defects.append("immature glaze")
    elif maturity == "over":
        defects.append("glaze running")
        if cone_diff > 0.8:
            defects.append("bloating")

    steam = _steam_risk(piece, curve)
    quartz = _quartz_risk(piece, curve)
    if steam > 0.25:
        defects.append("steam cracking risk")
    if quartz > 0.25:
        defects.append("quartz inversion cracking risk")
    crack_risk = _clamp01(1.0 - (1.0 - steam) * (1.0 - quartz))

    # Maturity quality: gentle slope inside the mature band, steeper out.
    distance = abs(cone_diff)
    if distance <= 0.5:
        quality = 1.0 - 0.2 * distance
    else:
        quality = 0.9 - 0.5 * (distance - 0.5)
    quality = _clamp01(quality)
    # Even uncracked, a risky firing leaves stressed, lower-grade ware.
    quality *= 1.0 - 0.35 * crack_risk

    if rng is not None:
        cracked = rng.random() < crack_risk
    else:
        cracked = crack_risk >= 0.5
    if cracked:
        quality = min(quality, 0.1)
        defects.append("cracked")

    return Outcome(
        piece_id=piece.id,
        maturity=maturity,
        quality=_clamp01(quality),
        cracked=cracked,
        crack_risk=crack_risk,
        defects=tuple(defects),
    )


def pack_loads(
    pieces: list[Piece],
    shelf_area_cm2: float = 2500.0,
    max_height_cm: float = 45.0,
    shelves_per_load: int = 4,
) -> list[list[Piece]]:
    """First-fit-decreasing packing by footprint onto kiln shelves.

    Pieces taller than ``max_height_cm`` or larger than a whole shelf
    are never dropped and never crash the packer: each goes in its own
    load, alone (that aloneness is the flag).
    """
    if shelf_area_cm2 <= 0:
        raise ValueError("shelf_area_cm2 must be positive")
    if max_height_cm <= 0:
        raise ValueError("max_height_cm must be positive")
    if shelves_per_load < 1:
        raise ValueError("shelves_per_load must be at least 1")

    ordered = sorted(pieces, key=lambda p: (-p.footprint_cm2, p.id))
    # Each open load: [pieces, remaining area per shelf]; oversize loads
    # are closed immediately and never receive another piece.
    open_loads: list[list] = []
    finished: list[list[Piece]] = []

    for piece in ordered:
        if piece.height_cm > max_height_cm or piece.footprint_cm2 > shelf_area_cm2:
            finished.append([piece])
            continue
        placed = False
        for load_pieces, shelves in open_loads:
            for i, remaining in enumerate(shelves):
                if piece.footprint_cm2 <= remaining:
                    shelves[i] = remaining - piece.footprint_cm2
                    load_pieces.append(piece)
                    placed = True
                    break
            if placed:
                break
        if not placed:
            shelves = [shelf_area_cm2] * shelves_per_load
            shelves[0] -= piece.footprint_cm2
            open_loads.append([[piece], shelves])

    return [load_pieces for load_pieces, _ in open_loads] + finished


def _metrics(
    pieces: list[Piece],
    outcomes: list[Outcome],
    loads: int,
    duration_hours_per_load: float,
    throughput_good_per_day: float,
    energy_proxy: float,
) -> dict:
    n = len(pieces)
    good = sum(1 for o in outcomes if o.quality >= 0.7 and not o.cracked)
    cracked = sum(1 for o in outcomes if o.cracked)
    mean_quality = sum(o.quality for o in outcomes) / n if n else 0.0
    return {
        "pieces": n,
        "loads": loads,
        "good": good,
        "cracked": cracked,
        "mean_quality": mean_quality,
        "crack_rate": cracked / n if n else 0.0,
        "good_rate": good / n if n else 0.0,
        "duration_hours_per_load": duration_hours_per_load,
        "throughput_good_per_day": throughput_good_per_day,
        "energy_proxy": energy_proxy,
        "cost_per_good": energy_proxy / max(good, 1),
    }


def simulate_batch(pieces: list[Piece], curve: FiringCurve, seed: int = 42) -> dict:
    """Fire every packed load on the same shared curve, sequentially.

    Energy proxy (invented): ``loads * duration_hours * (peak_c/1000)**2``.
    Throughput assumes one kiln running loads back to back.
    """
    loads = pack_loads(pieces)
    rng = random.Random(seed)
    outcomes = [evaluate_piece(p, curve, rng) for p in pieces]
    duration = curve.duration_hours()
    energy = len(loads) * duration * (curve.peak_c() / 1000.0) ** 2
    good = sum(1 for o in outcomes if o.quality >= 0.7 and not o.cracked)
    throughput = (
        (good / len(loads)) * (24.0 / duration) if loads and duration > 0 else 0.0
    )
    return _metrics(pieces, outcomes, len(loads), duration, throughput, energy)


def _ideal_curve(piece: Piece) -> FiringCurve:
    """A per-piece curve aimed exactly at the piece's target cone.

    Safe ramps throughout; wetter/thicker ware gets an even slower
    drying ramp and a drying hold. 15 min soak at peak, so the peak is
    set 3.75 C below the no-hold cone temperature to land on target.
    """
    soak_min = 15.0
    peak_c = (
        CONE6_C
        + (piece.target_cone - 6.0) * C_PER_CONE
        - HOLD_C_PER_MIN * soak_min
    )
    wet = piece.moisture > 0.15
    if piece.moisture > 0.25 or (wet and piece.thickness_mm > 15.0):
        steam_rate = 20.0
    elif wet:
        steam_rate = 30.0
    else:
        steam_rate = 60.0
    segments = [
        Segment(steam_rate, 120.0, hold_min=30.0 if wet else 0.0),
        Segment(steam_rate if wet else 80.0, 200.0),
        Segment(80.0, 500.0),
        Segment(40.0, 650.0),  # slow through quartz band
    ]
    if peak_c > 1050.0:
        segments.append(Segment(100.0, 1000.0))
    segments += [
        Segment(60.0, peak_c, hold_min=soak_min),
        Segment(-60.0, 650.0),
        Segment(-40.0, 500.0),
        Segment(-80.0, 100.0),
    ]
    return FiringCurve(f"ideal-{piece.id}", tuple(segments))


def simulate_continuous(
    pieces: list[Piece], seed: int = 42, overhead: float = 1.8
) -> dict:
    """Continuous (tunnel) baseline: each piece on its own ideal curve.

    Quality is high and cracking rare (but nonzero for wet, thick ware,
    whose steam risk survives even a slow drying ramp). The price: the
    energy proxy is paid per piece, multiplied by ``overhead`` (tunnel
    heat shared across ``TUNNEL_SHARING`` piece-equivalents), instead
    of being shared across a whole kiln load; throughput is capped by the
    invented tunnel rate ``TUNNEL_PIECES_PER_DAY``. ``loads`` counts
    per-piece firings, and ``duration_hours_per_load`` is the mean
    ideal-curve duration.
    """
    if overhead <= 0:
        raise ValueError("overhead must be positive")
    rng = random.Random(seed)
    outcomes: list[Outcome] = []
    energy = 0.0
    durations: list[float] = []
    for piece in pieces:
        curve = _ideal_curve(piece)
        outcomes.append(evaluate_piece(piece, curve, rng))
        durations.append(curve.duration_hours())
        energy += (
            curve.duration_hours()
            * (curve.peak_c() / 1000.0) ** 2
            * overhead
            / TUNNEL_SHARING
        )
    n = len(pieces)
    good = sum(1 for o in outcomes if o.quality >= 0.7 and not o.cracked)
    throughput = TUNNEL_PIECES_PER_DAY * (good / n) if n else 0.0
    mean_duration = sum(durations) / n if n else 0.0
    return _metrics(pieces, outcomes, n, mean_duration, throughput, energy)


def generate_pieces(n: int, seed: int = 42, mix: str = "uniform") -> list[Piece]:
    """Deterministic synthetic ware. Mixes:

    - ``uniform``: all cone-6 stoneware, dry — the batch kiln's best case.
    - ``mixed``: cones 5-7, three clays, varied thickness/moisture — one
      shared curve cannot suit them all.
    - ``wet``: high moisture, cone 6 — steam-cracking bait.
    - ``thick``: thick ware, cone 6 — quartz/steam stress.
    """
    if n < 0:
        raise ValueError("n must be non-negative")
    if mix not in ("uniform", "mixed", "wet", "thick"):
        raise ValueError(f"unknown mix {mix!r}; expected uniform/mixed/wet/thick")
    rng = random.Random(seed)
    pieces: list[Piece] = []
    for i in range(n):
        pid = f"{mix}-{i + 1:04d}"
        if mix == "uniform":
            piece = Piece(
                pid, "stoneware", 6.0,
                thickness_mm=rng.uniform(5.0, 8.0),
                moisture=rng.uniform(0.03, 0.06),
                footprint_cm2=rng.uniform(80.0, 250.0),
                height_cm=rng.uniform(8.0, 25.0),
                value=rng.uniform(20.0, 80.0),
            )
        elif mix == "mixed":
            clay = rng.choice(sorted(CLAYS))
            piece = Piece(
                pid, clay,
                target_cone=rng.choice([5.0, 5.5, 6.0, 6.5, 7.0]),
                thickness_mm=rng.uniform(4.0, 16.0),
                moisture=rng.uniform(0.03, 0.18),
                footprint_cm2=rng.uniform(60.0, 400.0),
                height_cm=rng.uniform(6.0, 35.0),
                value=rng.uniform(15.0, 150.0),
            )
        elif mix == "wet":
            piece = Piece(
                pid, rng.choice(["stoneware", "porcelain"]), 6.0,
                thickness_mm=rng.uniform(5.0, 12.0),
                moisture=rng.uniform(0.18, 0.35),
                footprint_cm2=rng.uniform(80.0, 300.0),
                height_cm=rng.uniform(8.0, 28.0),
                value=rng.uniform(20.0, 100.0),
            )
        else:  # thick
            piece = Piece(
                pid, rng.choice(["stoneware", "earthenware"]), 6.0,
                thickness_mm=rng.uniform(16.0, 30.0),
                moisture=rng.uniform(0.05, 0.12),
                footprint_cm2=rng.uniform(150.0, 500.0),
                height_cm=rng.uniform(10.0, 40.0),
                value=rng.uniform(30.0, 120.0),
            )
        pieces.append(piece)
    return pieces
