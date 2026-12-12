# Kiln Protocol — binding contract

Crazy slate 7. GeltraxGT only. Python stdlib only. Simulation, labelled
everywhere; invented constants stated, never presented as measured kiln data.

Idea: batch transformation by firing. A kiln load shares one temperature
curve; pieces in the load differ (clay, glaze cone target, thickness,
moisture), so one curve cannot be optimal for all of them. Cone equivalent
(heat work = peak temperature + hold), glaze maturation, cracking from
thermal shock (steam from wet ware, quartz inversion 500–650 °C), and kiln
load packing decide batch quality vs throughput. Baseline: continuous
(tunnel) processing where each piece gets its own curve at per-piece
overhead.

## Slice A — core (`kiln/__init__.py`, `kiln/core.py`, `tests/test_core.py`)

Dataclasses / functions, exact names:

- `Piece(id: str, clay: str, target_cone: float, thickness_mm: float,
  moisture: float, footprint_cm2: float, height_cm: float, value: float)`
  clay in {"earthenware", "stoneware", "porcelain"}; validate ranges,
  raise `ValueError` on invalid input.
- `Segment(rate_c_per_hour: float, target_c: float, hold_min: float = 0.0)`
- `FiringCurve(name: str, segments: tuple[Segment, ...])` with methods
  `peak_c() -> float`, `duration_hours() -> float` (ramp from 25 °C ambient,
  cooling segment = negative rate down to its target),
  `heat_work_cone() -> float` (documented model: cone from peak + hold at
  peak; e.g. cone 6 ≈ 1222 °C, roughly +25 °C per cone in this range,
  hold adds heat work), `max_ramp_between(lo_c, hi_c) -> float`
  (max |rate| of segments crossing that band, heating or cooling).
- Preset curves: `curve_careful()`, `curve_standard()`, `curve_rush()`
  (all peak near cone 6; rush = fast ramps + short/no hold + fast cool;
  careful = slow through steam + quartz bands, hold at peak, slow cool).
- `Outcome` dataclass: `piece_id, maturity ("under"|"mature"|"over"),
  quality (0..1), cracked (bool), crack_risk (0..1), defects (tuple[str,...])`
- `evaluate_piece(piece, curve, rng=None) -> Outcome` deterministic given
  rng; without rng use expected quality (no random crack draw: cracked =
  crack_risk >= 0.5). Rules must include: steam risk (moisture high +
  fast ramp below 200 °C), quartz-inversion risk (fast ramp/cool through
  500–650 °C, worse for thick pieces), cone mismatch (heat work vs
  target_cone: within ±0.5 mature; under = immature glaze; over =
  bloating/running), quality combines maturity distance + defects,
  cracked pieces quality <= 0.1.
- `pack_loads(pieces, shelf_area_cm2=2500.0, max_height_cm=45.0,
  shelves_per_load=4) -> list[list[Piece]]` first-fit-decreasing by
  footprint; pieces taller than max_height or larger than a shelf go in
  their own load flagged by being alone (never dropped, never crash).
- `simulate_batch(pieces, curve, seed=42) -> dict` metrics keys exactly:
  `pieces, loads, good (quality>=0.7 and not cracked), cracked,
  mean_quality, crack_rate, good_rate, duration_hours_per_load,
  throughput_good_per_day, energy_proxy, cost_per_good`
  energy_proxy = loads * duration_hours * (peak_c/1000)**2 (stated model);
  cost_per_good = energy_proxy / max(good,1).
- `simulate_continuous(pieces, seed=42, overhead=1.8) -> dict` same keys:
  each piece fired on its own ideal curve (target cone, safe ramps) but
  energy_proxy multiplied by overhead per piece and throughput limited by
  a stated tunnel rate; quality high, cracking rare but nonzero for wet
  thick pieces. Document constants.
- `generate_pieces(n, seed=42, mix="uniform") -> list[Piece]` mixes:
  "uniform" (all cone 6 stoneware, dry), "mixed" (cones 5–7, three clays,
  varied thickness/moisture), "wet" (high moisture), "thick" (thick ware).
  Deterministic per seed.

Tests: cone model monotonic in peak/hold, rush cracks wet/thick more than
careful, mixed load quality < uniform on same curve, packing never loses
pieces, continuous quality >= batch on mixed but cost_per_good higher,
determinism, validation errors.

## Slice B — SPEC + bench + CLI (`SPEC.md`, `bench/bench.py`, `bin/kiln`,
## `tests/test_bench_cli.py`)

- `SPEC.md` RFC-style, explicitly not IETF: model, curve segments, cone /
  heat-work model, crack mechanisms, packing, batch vs continuous,
  measurement rules, abuse/gaming (cone lying, moisture hiding), honest
  limits (invented constants, no real kiln data).
- `bench/bench.py`: scenarios uniform/mixed/wet/thick ×
  careful/standard/rush batch + continuous, >= 5 seeds averaged,
  writes `bench/results.json`. MUST refuse (exit 2, no results file
  written) if `kiln.core` import fails — never fabricate numbers.
  Do not commit results.json in slice B; integration generates it.
- `bin/kiln demo|bench|sim` exit 0/2/1 (2 = usage/refusal, 1 = error),
  executable bit set. demo prints a small real run summary.

## Slice C — demo (`web/index.html`, `web/kiln.js`, `web/favicon.svg`,
## root `index.html` redirect, `tests/test_demo.py`)

- Self-contained, zero external resources. Canvas firing curve (temp vs
  time) with steam/quartz bands marked, curve selector
  (careful/standard/rush), load selector (uniform/mixed/wet/thick),
  kiln shelf visualisation with pieces coloured by outcome + outcome in
  words (not colour alone), counters (good/cracked/mean quality/
  throughput), batch-vs-continuous comparison line, honest simulation
  label, loading state, keyboard + prefers-reduced-motion support.
- JS mirrors core rules in miniature; bench numbers are authoritative
  (state on page). Tests: files exist, no external URLs, label present.

## Integration (coordinator)

Merge slices only after green CI (Python 3.10 + 3.12). Then real
benchmark -> `bench/results.json`, screenshots/GIF (headless Chromium,
unique port, ffmpeg), full README with honest losses, exec-bit fix if
API push drops it, fresh-clone verification, CI green on final main,
Pages 200 by curl.
