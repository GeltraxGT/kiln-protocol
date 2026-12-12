# Kiln Protocol

Batch transformation by firing: one temperature curve shared by a whole
kiln load of different pieces. Cone equivalents (heat work = peak +
hold), glaze maturation, cracking from thermal shock (steam from wet
ware, quartz inversion 500–650 °C), and kiln load packing decide batch
quality vs throughput — measured against continuous (tunnel) processing
where every piece gets its own ideal curve.

**Live demo:** https://geltraxgt.github.io/kiln-protocol/
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Demo](docs/screenshots/demo.png)
![Firing curves and loads](docs/screenshots/firing.gif)

> Simulation with invented constants, labelled everywhere. Not measured
> kiln data; numbers measure the mechanism, not a real kiln.

## The idea

A batch is a compromise made physical. Every piece in the load rides the
same curve, but pieces differ — clay, glaze cone target, thickness,
moisture — so the curve that matures one under-fires another, and the
ramp that saves time cracks the wet and the thick. Continuous processing
removes the compromise (each piece on its own curve) and pays per-piece
overhead for it. Which side wins depends entirely on how uniform the
load is — that dependence is the result.

Curves: `careful` (35.0 h, cone 5.92), `standard` (18.4 h, cone 6.10),
`rush` (8.7 h, cone 6.32 — higher peak, no hold, fast ramps and cool).
Loads: `uniform` (cone 6 stoneware, dry), `mixed` (cones 5–7, three
clays), `wet` (high moisture), `thick` (thick ware). Packing is
first-fit-decreasing by footprint onto shelves; oversize pieces fire
alone, never dropped.

## Benchmark (real run, `bench/results.json`, 120 pieces/seed, 5 seeds)

| load | strategy | good rate | crack rate | mean quality | good/day | cost/good |
|---|---|---:|---:|---:|---:|---:|
| uniform | careful | 1.000 | 0.000 | 0.984 | 35.7 | 1.03 |
| uniform | standard | 0.930 | 0.070 | 0.899 | 63.2 | 0.59 |
| uniform | rush | 0.635 | 0.365 | 0.560 | 91.4 | 0.42 |
| uniform | continuous | 1.000 | 0.000 | 1.000 | 96.0 | 3.81 |
| mixed | careful | 0.565 | 0.068 | 0.753 | 15.5 | 2.30 |
| mixed | standard | 0.487 | 0.185 | 0.642 | 25.4 | 1.41 |
| mixed | rush | 0.163 | 0.562 | 0.337 | 18.1 | 2.05 |
| mixed | continuous | **0.935** | 0.065 | **0.927** | **89.8** | 4.18 |
| wet | careful | 0.742 | 0.258 | 0.697 | 20.3 | 1.74 |
| wet | standard | 0.482 | 0.518 | 0.445 | 25.2 | 1.43 |
| wet | rush | **0.000** | **0.962** | 0.121 | 0.0 | 39.34 |
| wet | continuous | **0.880** | 0.120 | **0.864** | **84.5** | 4.99 |
| thick | careful | 0.968 | 0.032 | 0.947 | 19.1 | 1.87 |
| thick | standard | 0.812 | 0.188 | 0.771 | 30.6 | 1.18 |
| thick | rush | 0.293 | 0.645 | 0.324 | 23.4 | 1.57 |
| thick | continuous | 0.953 | 0.047 | 0.946 | 91.5 | 4.00 |

Honest reading:

- **Uniform load: batch wins on cost, and it isn't close.** Standard
  batch makes good pieces at 0.59 cost units vs continuous 3.81
  (~6.5× cheaper) at 93% good rate. If your ware is uniform and dry,
  the tunnel is money burned for quality you already had.
- **Mixed load: the compromise bites.** One curve cannot mature cones
  5–7 at once — best batch good rate is 0.565 (careful, and slow),
  continuous 0.935 at ~3× the cost per good piece of standard batch.
  Sorting loads by cone before firing is worth more than any curve
  cleverness; the model makes that measurable.
- **Rush is a trap except on uniform ware.** On wet ware it is
  catastrophic: 96% cracked, zero good, cost per good 39.3 — steam
  does not negotiate. Even careful firing cracks 26% of wet ware;
  drying before firing beats every curve choice.
- **Continuous wins quality and throughput everywhere** (its tunnel
  rate cap is generous in this model) and loses cost everywhere.
  Its cracking is rare but nonzero (wet 12%) — ideal curves cannot
  fully save wet thick ware either.
- Careful vs standard: careful buys quality with time (35 h vs 18 h);
  on uniform ware standard is the sweet spot, on thick ware careful's
  slow quartz-band transit is what saves the load (crack 0.032 vs
  0.188).

## Run it

```sh
./bin/kiln demo     # small real run, batch vs continuous
./bin/kiln bench    # full benchmark -> bench/results.json
./bin/kiln sim --mix mixed --strategy careful
python3 -m unittest discover -s tests -v
```

Exit codes: 0 ok, 2 usage/refusal (including bench refusing to
fabricate without the core), 1 error. Python stdlib only.

## Honest limits

Invented constants throughout: cone model (cone 6 ≈ 1222 °C, +25 °C per
cone, hold credit), crack-risk coefficients, energy proxy
(`loads × duration × (peak/1000)²`), continuous overhead and tunnel
sharing/rate. No real kiln data, no atmosphere/reduction, no kiln
temperature gradients (real kilns fire unevenly — top vs bottom can
differ by a cone), no glaze chemistry, packing is 2-D shelf area only.
The demo mirrors the rules in miniature; bench numbers are
authoritative. Inspired by real ceramics practice; not a firing guide —
do not fire real ware from these curves.

## Layout

- `kiln/core.py` — pieces, curves, cone model, crack rules, packing,
  batch vs continuous simulation
- `SPEC.md` — protocol-shaped specification of the model
- `bench/bench.py` — benchmark (refuses without core, never fabricates)
- `bin/kiln` — CLI
- `web/` — self-contained demo (zero external resources)

Crazy slate 7 · MIT
