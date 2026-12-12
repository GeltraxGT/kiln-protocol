# Kiln Protocol Specification

```text
Title:        Kiln Protocol — batch firing as a shared-curve problem
Status:       Experimental simulation specification
Version:      0.1 (crazy slate 7)
Category:     Informational, project-local
```

> **This document is explicitly not an IETF document.** It is not an RFC,
> it has not been reviewed, adopted, or endorsed by the IETF, the IRTF, or
> any standards body, and it must not be cited as one. It borrows the
> sectioned style of an RFC only because that style is a convenient way to
> state a model, its rules, and its limits precisely. The key words
> "MUST", "MUST NOT", "SHOULD", and "MAY" below describe conformance to
> *this project's contract* (`CONTRACT.md`), not to any external standard.
>
> **This is a simulation with invented constants.** Every number in the
> model that is not a definition is made up for the simulation. Nothing
> here is measured kiln data, and nothing here is guidance for operating
> a real kiln. See Section 11, "Honest limits", and Section 12, "Safety".

## Abstract

A kiln load is a batch transformation: every piece in the load shares one
temperature curve, but the pieces differ — clay body, target cone
(heat-work requirement), thickness, moisture, footprint, and height — so
no single curve can be optimal for all of them. Kiln Protocol models that
tension. It defines pieces, firing curves made of ramp/hold segments, a
cone-equivalent heat-work model, thermal-shock crack mechanisms (steam
from wet ware and quartz inversion), shelf packing of a load, and two
ways of firing a population of pieces: **batch** (shared curve, packed
loads) and **continuous** (a tunnel in which each piece gets its own
ideal curve at a per-piece overhead). The point of the exercise is the
comparison: batch firing wins on throughput and energy proxy when the
load is homogeneous, and loses quality — sometimes badly — when it is
not. The benchmark in `bench/bench.py` measures that trade-off under the
rules in Section 9, losses included.

## 1. Introduction

Batch processing is usually discussed as a scheduling problem: group
items, process the group, amortise the fixed cost. Firing makes the cost
of grouping physical. The shared resource is not just time in the kiln;
it is the *shape* of the temperature curve itself, and that shape is
simultaneously:

- too hot or too cold (in heat-work terms) for pieces whose target cone
  differs from the curve's cone equivalent;
- too fast through the low-temperature band for wet pieces, which can
  crack or blow apart from steam;
- too fast through the quartz-inversion band for thick pieces, on the
  way up and on the way down.

Continuous processing removes the sharing: each piece gets the curve it
wants. It pays for that with a per-piece overhead and a finite tunnel
rate. Neither approach dominates; which one wins depends on how mixed
the population is. That dependence is the whole subject of this
specification.

### 1.1 Scope

This specification covers:

- the data model for pieces and firing curves (Sections 3–4);
- the cone / heat-work model (Section 5);
- outcome evaluation, including crack mechanisms (Section 6);
- load packing (Section 7);
- batch and continuous simulation and their metrics (Section 8);
- how results MUST be measured and reported (Section 9);
- abuse and gaming of the model's inputs (Section 10);
- honest limits (Section 11) and safety (Section 12).

It does not cover real kiln control, real glaze chemistry, kiln
atmosphere, or any physical firing schedule. The authoritative
implementation of the model is `kiln/core.py`; where this document and
the code disagree about a constant, the code is what ran, and the
disagreement is a bug in one of them to be reported, not silently
resolved.

## 2. Terminology

- **Piece**: one item of ware, described in Section 3.
- **Segment**: one ramp (at a signed rate, in °C per hour) to a target
  temperature, optionally followed by a hold (Section 4).
- **Firing curve**: an ordered tuple of segments, starting from an
  ambient temperature of 25 °C.
- **Peak**: the highest target temperature on a curve.
- **Cone / cone equivalent**: a heat-work unit. A pyrometric cone bends
  after absorbing a certain amount of heat work — temperature *and*
  time — so "cone 6" is not simply a temperature. Section 5 defines
  the simulation's cone model.
- **Heat work**: the combined effect of peak temperature and hold time
  at or near the peak, expressed here as a cone equivalent.
- **Maturity**: whether the heat work a piece received matches its
  target cone: `under`, `mature`, or `over` (Section 6.3).
- **Load**: a set of pieces fired together on one curve, packed onto
  shelves (Section 7).
- **Batch**: firing packed loads, each load sharing one curve.
- **Continuous**: firing each piece on its own ideal curve in a tunnel,
  at an overhead (Section 8.2).
- **Good piece**: a piece with quality ≥ 0.7 that is not cracked. This
  is a definition of the simulation, not a pottery judgement.
- **Energy proxy**: the simulation's stand-in for energy cost
  (Section 8.3). It is not kilowatt-hours.

## 3. Model: pieces

A `Piece` has exactly these fields:

| Field           | Type  | Meaning                                             |
|-----------------|-------|-----------------------------------------------------|
| `id`            | str   | Identifier, unique within a population by convention |
| `clay`          | str   | One of `earthenware`, `stoneware`, `porcelain`      |
| `target_cone`   | float | Heat work the piece wants, in cone units            |
| `thickness_mm`  | float | Wall thickness; thick ware is more shock-sensitive  |
| `moisture`      | float | Residual moisture fraction; wet ware risks steam    |
| `footprint_cm2` | float | Shelf area the piece occupies                       |
| `height_cm`     | float | Piece height, against the shelf height limit        |
| `value`         | float | Nominal value; carried for reporting, not physics   |

Implementations MUST validate inputs and raise `ValueError` on invalid
input: an unknown clay, non-positive dimensions or footprint, a moisture
outside its fraction range, or a target cone outside the modelled range
are all errors, never silently clamped. Silent clamping would hide
exactly the input abuse discussed in Section 10.

Populations are produced by `generate_pieces(n, seed=42, mix=...)`,
deterministic for a given seed. The defined mixes are:

- `uniform` — all cone 6 stoneware, dry: the homogeneous load batch
  firing is good at;
- `mixed` — cones 5–7, all three clays, varied thickness and moisture:
  the realistic, hostile load;
- `wet` — high moisture: stresses the steam mechanism;
- `thick` — thick ware: stresses the quartz-inversion mechanism.

A benchmark that only ran `uniform` would be marketing. Section 9
requires all four mixes.

## 4. Model: firing curves

A `Segment` is `(rate_c_per_hour, target_c, hold_min=0.0)`. The rate is
signed: positive heats toward `target_c`, negative cools toward it. A
`FiringCurve` is a name plus an ordered tuple of segments. Curves start
at an ambient temperature of 25 °C, and each segment starts where the
previous one ended.

Derived quantities:

- `peak_c()` — the maximum `target_c` over the segments.
- `duration_hours()` — total time: for each segment, the ramp time
  `|target_c − start_c| / |rate_c_per_hour|` plus `hold_min / 60`. A
  cooling segment is a negative rate down to its target and takes time
  like any other segment; a curve is not finished at its peak.
- `heat_work_cone()` — the cone equivalent of the curve (Section 5).
- `max_ramp_between(lo_c, hi_c)` — the maximum `|rate|` among segments
  whose temperature span crosses the band `[lo_c, hi_c]`, heating or
  cooling. This is the primitive the crack mechanisms use: what matters
  is not the average ramp but the fastest crossing of a dangerous band.

Three preset curves are defined, all peaking near cone 6:

- `curve_careful()` — slow through the steam band (below 200 °C) and
  the quartz band (500–650 °C), a hold at peak, and a slow cool.
  Long duration; kind to wet and thick ware.
- `curve_standard()` — moderate ramps, a short or modest hold, a
  moderate cool. The default compromise.
- `curve_rush()` — fast ramps, short or no hold, fast cool. Short
  duration; hostile to wet and thick ware, and its missing hold costs
  heat work, so it can under-fire even at the same peak temperature.

The presets are points in a space, not recommendations. A curve that
peaks at the right temperature but ramps recklessly is a bad curve, and
the model MUST be able to say so through cracked pieces, not just
through a lower maturity score.

## 5. Cone and heat-work model

Heat work is temperature integrated over time near the top of the
firing, which is why a cone is not a thermometer reading: a long hold
at a slightly lower peak can do the same work as a brief touch of a
higher peak.

The simulation's model is deliberately small:

- Cone 6 corresponds to a peak of approximately 1222 °C.
- In the modelled range, one cone is roughly 25 °C of peak temperature.
- Hold time at the peak adds heat work: `heat_work_cone()` MUST be
  monotonically non-decreasing in both peak temperature and hold time.
  A curve that peaks higher, or holds longer at the same peak, MUST NOT
  report less heat work.

The exact coefficients mapping hold minutes to cone fraction live in
`kiln/core.py` and are invented constants. They are chosen so that the
qualitative behaviour is right — hold matters, peak matters more, and
`curve_rush()` pays for its missing hold — not fitted to any real cone
chart. Implementations MUST document their coefficients in code, and
reports MUST NOT present the resulting cone equivalents as measured
heat work.

Note the consequence for batch firing: the curve has *one* heat-work
value, but the load contains pieces with *several* target cones. At most
one target can be matched exactly. That mismatch is not a tuning failure
to be optimised away; it is the structural cost of sharing the curve,
and it is what the `mixed` mix exists to expose.

## 6. Outcome evaluation

`evaluate_piece(piece, curve, rng=None)` returns an `Outcome`:

| Field        | Meaning                                                      |
|--------------|--------------------------------------------------------------|
| `piece_id`   | The piece evaluated                                          |
| `maturity`   | `under`, `mature`, or `over` (Section 6.3)                   |
| `quality`    | 0..1 combined score (Section 6.4)                            |
| `cracked`    | Whether the piece cracked                                    |
| `crack_risk` | 0..1 modelled probability of cracking                        |
| `defects`    | Tuple of named defects, e.g. steam or quartz cracking, under- or over-firing defects |

Evaluation MUST be deterministic given the random generator. Without an
`rng`, evaluation uses expected quality and MUST NOT make a random crack
draw: `cracked` is then `crack_risk >= 0.5`. With an `rng`, cracking is
drawn against `crack_risk`. Either way, the same inputs and seed MUST
reproduce the same outcome; an irreproducible benchmark is an anecdote.

### 6.1 Steam cracking

Wet ware heated quickly below 200 °C turns residual moisture to steam
faster than it can escape. The model MUST include a steam-risk term that
increases with the piece's `moisture` and with the curve's ramp rate
below 200 °C (via `max_ramp_between` over that band). A dry piece on a
fast ramp and a wet piece on a slow ramp MUST both be safer than a wet
piece on a fast ramp; risk lives in the combination, not in either
factor alone.

### 6.2 Quartz-inversion cracking

Quartz in the clay body undergoes a crystal inversion in the
500–650 °C band, with a volume change. Crossing that band quickly —
heating *or cooling* — stresses the piece, and thick pieces, which
sustain larger internal temperature gradients, suffer more. The model
MUST include a quartz-risk term that increases with the fastest band
crossing in either direction and with `thickness_mm`. A curve that
heats gently but cools recklessly through the band MUST be penalised;
cooling is part of the firing, not an epilogue.

### 6.3 Cone mismatch and maturity

Let `delta = curve.heat_work_cone() − piece.target_cone`:

- `|delta| ≤ 0.5` — `mature`: glaze and body got the heat work they
  wanted.
- `delta < −0.5` — `under`: immature glaze, under-vitrified body.
- `delta > 0.5` — `over`: bloating, running glaze, distortion.

The ±0.5 cone window is an invented constant, stated here so results
can be interpreted against it. Quality MUST degrade as `|delta|` grows
beyond the window, in both directions; over-firing is not "extra good".

### 6.4 Quality

Quality in 0..1 combines maturity distance and defects: a mature,
uncracked piece scores high; under- or over-firing and each defect pull
the score down. A cracked piece MUST have quality ≤ 0.1 regardless of
its maturity — a perfectly matured shard is still a shard. Quality is
the simulation's scalar summary, and like every scalar summary it hides
structure; reports SHOULD show crack rate and maturity alongside mean
quality rather than quality alone.

## 7. Load packing

`pack_loads(pieces, shelf_area_cm2=2500.0, max_height_cm=45.0,
shelves_per_load=4)` packs pieces into loads by first-fit-decreasing on
footprint: sort largest first, place each piece on the first shelf with
room, open shelves and loads as needed. A load therefore offers
`shelves_per_load × shelf_area_cm2` of shelf area in the default
configuration.

Rules:

- Packing MUST NOT lose pieces. Every input piece appears in exactly
  one load.
- A piece taller than `max_height_cm`, or with a footprint larger than
  one shelf, goes in a load of its own — alone, flagged by being alone.
  It MUST NOT be dropped and MUST NOT crash the packing. Oversize ware
  is a real scheduling problem, and silently discarding it would flatter
  every throughput number downstream.
- Packing is geometric only in footprint and height. It does not model
  heat circulation, shelf shadowing, or thermal mass distribution
  (Section 11).

Packing interacts with quality only through load count: more loads mean
more firings, more duration, and more energy proxy for the same pieces.
How pieces are grouped does not change the curve they share in this
model — a stated simplification, since in a real kiln position in the
load matters.

## 8. Batch vs continuous

Both simulators return a metrics dictionary with exactly these keys:

```text
pieces, loads, good, cracked, mean_quality, crack_rate, good_rate,
duration_hours_per_load, throughput_good_per_day, energy_proxy,
cost_per_good
```

where `good` counts pieces with quality ≥ 0.7 that are not cracked,
`crack_rate = cracked / pieces`, `good_rate = good / pieces`, and the
remaining keys are defined below. Implementations MUST NOT add, drop,
or rename keys; the benchmark and any comparison table depend on the
exact set.

### 8.1 Batch

`simulate_batch(pieces, curve, seed=42)` packs the pieces into loads
(Section 7) and evaluates every piece against the one shared `curve`.
`loads` is the number of packed loads, `duration_hours_per_load` is the
curve's duration, and throughput derives from good pieces per load
cycle: a load that takes most of a day cannot be wished into hourly
output, and a curve that cracks a third of the load does not get to
count the shards as throughput.

### 8.2 Continuous

`simulate_continuous(pieces, seed=42, overhead=1.8)` fires each piece
on its own ideal curve: matched to its target cone, with safe ramps
through the steam and quartz bands. Quality is therefore high and
cracking rare — but not zero: a sufficiently wet, thick piece retains
some risk even on a kind curve, because the model must not pretend the
tunnel abolishes physics. In exchange, the energy proxy is multiplied
by `overhead` per piece (default 1.8, an invented constant), and
throughput is limited by a stated tunnel rate rather than by load
cycles. The tunnel rate constant MUST be documented in code.

Continuous is the baseline that prices the shared curve. On a `mixed`
population it SHOULD beat batch on quality and lose on `cost_per_good`;
if a change to the model makes it win on both, or lose on both, that is
a finding to report prominently, not a result to tune away.

### 8.3 Energy proxy and cost per good piece

```text
energy_proxy  = loads × duration_hours × (peak_c / 1000)^2
cost_per_good = energy_proxy / max(good, 1)
```

for batch, with the continuous variant applying its per-piece overhead
as described in Section 8.2. The quadratic peak term is a stated model,
not a measurement: hotter and longer costs more, superlinearly in peak.
`cost_per_good` divides by good pieces, not by pieces fired, so a cheap
firing that ruins the load is correctly expensive. The `max(good, 1)`
guard prevents division by zero; a run with zero good pieces has a
finite but meaningless cost, and reports MUST say so rather than
quoting the number.

## 9. Measurement rules

These rules exist so that the numbers mean the same thing every time
they are quoted, and so that favourable slices cannot be cherry-picked.

1. **Scenarios.** The benchmark MUST run every combination of mix
   (`uniform`, `mixed`, `wet`, `thick`) and strategy (`careful`,
   `standard`, `rush` batch curves, plus `continuous`): sixteen
   scenarios, no omissions. A strategy that embarrasses itself on `wet`
   ware appears in the table anyway.
2. **Seeds.** Each scenario MUST be averaged over at least five seeds.
   The seeds used MUST be recorded in the results. Single-seed results
   MUST NOT be quoted as findings.
3. **Population size.** The number of pieces per seed MUST be recorded
   in the results and held constant across scenarios within a run, so
   scenarios differ by mix and strategy, not by sample size.
4. **Averaging.** Reported scenario metrics are the arithmetic mean of
   the per-seed metrics. Per-seed runs SHOULD be retained in the results
   file so variance is inspectable.
5. **No fabricated numbers.** `bench/bench.py` MUST refuse to run —
   exit code 2, and no results file written — if `kiln.core` cannot be
   imported. A benchmark that invents numbers when the model is absent
   is worse than no benchmark. The same refusal applies to the CLI's
   `demo`, `bench`, and `sim` commands.
6. **Results provenance.** `bench/results.json` is generated by running
   the benchmark against the real core at integration time. It MUST NOT
   be hand-edited, and it MUST carry the simulation label and the seeds
   and population size that produced it.
7. **Honest reporting.** Summaries MUST include losses: where batch
   loses to continuous, where `rush` cracks the load, where a mix
   defeats every curve. Selecting only the winning cells violates this
   specification even if every quoted number is accurate.
8. **Determinism.** Re-running the benchmark with the same code, seeds,
   and population size MUST reproduce the same results. If it does not,
   the discrepancy is a bug to fix before any number is quoted.

## 10. Abuse and gaming

The model trusts its inputs, which makes the inputs the attack surface.
In a setting where firing slots, shelf space, or quality scores carry
value — a shared studio kiln, a production queue, a leaderboard built
on this simulation — participants can game the model without touching
the kiln:

- **Cone lying.** Declaring a `target_cone` that matches the scheduled
  curve rather than the clay and glaze actually used. The piece then
  scores `mature` on paper while the real ware under- or over-fires.
  The simulation cannot detect this; it evaluates the declared cone.
- **Moisture hiding.** Under-reporting `moisture` (or thickness) so a
  wet, thick piece is scheduled onto a fast curve it cannot survive —
  or, in reverse, over-reporting fragility to claim a slow, careful
  firing at others' expense. Declared moisture is not measured
  moisture.
- **Footprint shrinking.** Under-reporting `footprint_cm2` or
  `height_cm` to pack more pieces per load than the shelves hold,
  flattering throughput and `cost_per_good` while the physical load
  does not fit.
- **Mix shopping.** Reporting only the `uniform` scenario, or re-rolling
  seeds until a favourable one appears. Section 9 exists precisely to
  make this a specification violation rather than a presentation
  choice.
- **Value inflation.** If `value` ever feeds a ranking, inflating it
  costs nothing in the model. Any future use of `value` in scoring MUST
  treat it as untrusted.

Mitigations, in a real deployment, are physical and procedural, not
mathematical: witness cones and test tiles in the load, weighing ware
to check moisture claims, measuring footprints at load-in, fixed seed
sets, and publishing all sixteen scenarios. Within this simulation, the
mitigation is labelling: inputs are declarations, outcomes are
consequences of declarations, and no result here certifies any real
piece of pottery.

## 11. Honest limits

- **Invented constants.** The cone spacing (~25 °C per cone near cone
  6), the hold-to-heat-work coefficients, the ±0.5 cone maturity
  window, crack-risk coefficients, the continuous overhead (1.8), the
  tunnel rate, and the energy-proxy formula are all invented. They are
  chosen for qualitatively sensible behaviour, not fitted to data.
- **No real kiln data.** No firing was measured to build or validate
  this model. Real cones, clay bodies, and glazes will disagree with it
  in detail and possibly in direction for specific materials.
- **No atmosphere or chemistry.** Oxidation/reduction, glaze
  composition, clay-body vitrification ranges, and cristobalite
  behaviour are absent. `clay` currently modulates risk only as the
  code defines; it is not a materials model.
- **No kiln non-uniformity.** Every piece in a load sees the identical
  curve. Real kilns have hot and cold spots, and position in the load
  changes outcomes; here, packing affects only load count.
- **No thermal mass or furniture.** Shelves, posts, and the ware itself
  absorb heat and slow real ramps; the curve here is the curve
  delivered, not the curve programmed.
- **Energy proxy is not energy.** It is a dimensionless stand-in with a
  stated formula. It MUST NOT be quoted in kilowatt-hours, currency, or
  carbon.
- **Quality is a scalar invention.** Real quality is multi-dimensional
  and partly aesthetic. The 0.7 "good" threshold and the 0.1 cracked
  cap are conventions of this simulation.
- **Small-model risk.** With this few mechanisms, the benchmark mostly
  rediscovers its own assumptions: careful curves protect wet ware
  because the steam term says so. The value of the exercise is making
  the batch-vs-continuous trade-off explicit and measurable, not
  discovering new ceramics.

## 12. Safety

This specification describes a simulation. It is not a firing schedule,
and its preset curves MUST NOT be used to operate a real kiln. Real
kilns reach temperatures that destroy equipment and injure people;
anyone firing real ware should follow the kiln manufacturer's
instructions and established ceramics practice. Nothing in this
document overrides that.

## 13. Security considerations

The simulation itself has no network surface, no credentials, and no
persistent state beyond `bench/results.json`. The relevant risks are
integrity risks to reported numbers: fabricated results when the core
is absent (Section 9, rule 5), hand-edited results files (rule 6),
seed shopping and scenario selection (Section 10), and input gaming
(Section 10). The CLI and benchmark MUST fail closed — refusing with
exit code 2 — rather than emitting plausible-looking output when the
model cannot be loaded.

## 14. IANA considerations

None. This document requests no registrations, defines no protocol
numbers, and — per the notice at the top — is not an IETF document.

## 15. References

No external references are normative. The ceramic concepts named here —
pyrometric cones and heat work, steam cracking of wet ware, quartz
inversion in the 500–650 °C band — are standard ceramics knowledge; the
quantitative model built on them in this project is original, invented,
and unvalidated (Section 11). The binding project contract is
`CONTRACT.md` in this repository, and the authoritative implementation
is `kiln/core.py`.
