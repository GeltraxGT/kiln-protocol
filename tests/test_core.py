import random
import unittest

from kiln import (
    FiringCurve,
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

METRIC_KEYS = {
    "pieces", "loads", "good", "cracked", "mean_quality", "crack_rate",
    "good_rate", "duration_hours_per_load", "throughput_good_per_day",
    "energy_proxy", "cost_per_good",
}


def piece(**overrides):
    base = dict(
        id="p1", clay="stoneware", target_cone=6.0, thickness_mm=6.0,
        moisture=0.04, footprint_cm2=150.0, height_cm=15.0, value=50.0,
    )
    base.update(overrides)
    return Piece(**base)


def curve_to(peak_c, hold_min=0.0):
    return FiringCurve(
        "test",
        (Segment(100.0, peak_c, hold_min=hold_min), Segment(-100.0, 100.0)),
    )


class Validation(unittest.TestCase):
    def test_piece_rejects_bad_clay_and_ranges(self):
        for overrides in (
            {"clay": "glass"},
            {"id": "  "},
            {"target_cone": 0.0},
            {"target_cone": 20.0},
            {"thickness_mm": 0.0},
            {"moisture": -0.1},
            {"moisture": 1.5},
            {"footprint_cm2": 0.0},
            {"height_cm": -1.0},
            {"value": -5.0},
        ):
            with self.assertRaises(ValueError, msg=str(overrides)):
                piece(**overrides)

    def test_segment_and_curve_validation(self):
        with self.assertRaises(ValueError):
            Segment(0.0, 500.0)
        with self.assertRaises(ValueError):
            Segment(100.0, 500.0, hold_min=-1.0)
        with self.assertRaises(ValueError):
            FiringCurve("empty", ())
        with self.assertRaises(ValueError):
            curve_standard().max_ramp_between(650.0, 500.0)

    def test_generate_and_pack_validation(self):
        with self.assertRaises(ValueError):
            generate_pieces(10, mix="soggy")
        with self.assertRaises(ValueError):
            generate_pieces(-1)
        with self.assertRaises(ValueError):
            pack_loads([piece()], shelf_area_cm2=0.0)
        with self.assertRaises(ValueError):
            simulate_continuous([piece()], overhead=0.0)


class CurveModel(unittest.TestCase):
    def test_cone_model_monotonic_in_peak_and_hold(self):
        cones_by_peak = [curve_to(p).heat_work_cone() for p in (1150, 1200, 1222, 1250)]
        self.assertEqual(cones_by_peak, sorted(cones_by_peak))
        self.assertAlmostEqual(curve_to(1222.0).heat_work_cone(), 6.0)
        cones_by_hold = [
            curve_to(1222.0, hold_min=h).heat_work_cone() for h in (0, 10, 30, 60)
        ]
        self.assertEqual(cones_by_hold, sorted(cones_by_hold))
        self.assertGreater(cones_by_hold[-1], cones_by_hold[0])

    def test_presets_peak_near_cone6_and_order_by_speed(self):
        for fn in (curve_careful, curve_standard, curve_rush):
            self.assertTrue(5.5 <= fn().heat_work_cone() <= 6.5, fn().name)
        self.assertGreater(
            curve_careful().duration_hours(), curve_standard().duration_hours()
        )
        self.assertGreater(
            curve_standard().duration_hours(), curve_rush().duration_hours()
        )

    def test_duration_and_max_ramp(self):
        curve = FiringCurve(
            "t",
            (Segment(100.0, 225.0, hold_min=30.0), Segment(-50.0, 125.0)),
        )
        # 200C at 100/h = 2h, + 0.5h hold, + 100C cooling at 50/h = 2h.
        self.assertAlmostEqual(curve.duration_hours(), 4.5)
        self.assertEqual(curve.peak_c(), 225.0)
        self.assertEqual(curve.max_ramp_between(500.0, 650.0), 0.0)
        # Cooling segments count toward max ramp in a band.
        self.assertEqual(curve_rush().max_ramp_between(500.0, 650.0), 300.0)
        self.assertLessEqual(curve_careful().max_ramp_between(500.0, 650.0), 80.0)


class EvaluatePiece(unittest.TestCase):
    def test_maturity_bands_and_defects(self):
        self.assertEqual(evaluate_piece(piece(), curve_standard()).maturity, "mature")
        under = evaluate_piece(piece(target_cone=8.0), curve_standard())
        self.assertEqual(under.maturity, "under")
        self.assertIn("immature glaze", under.defects)
        over = evaluate_piece(piece(target_cone=4.0), curve_standard())
        self.assertEqual(over.maturity, "over")
        self.assertIn("bloating", over.defects)
        self.assertLess(under.quality, evaluate_piece(piece(), curve_standard()).quality)

    def test_rush_cracks_wet_and_thick_more_than_careful(self):
        for mix in ("wet", "thick"):
            pieces = generate_pieces(100, seed=42, mix=mix)
            careful = simulate_batch(pieces, curve_careful(), seed=42)
            rush = simulate_batch(pieces, curve_rush(), seed=42)
            self.assertGreater(rush["crack_rate"], careful["crack_rate"], mix)
            self.assertGreater(rush["cracked"], careful["cracked"], mix)

    def test_steam_and_quartz_risks_individually(self):
        wet = piece(moisture=0.32)
        self.assertGreater(
            evaluate_piece(wet, curve_rush()).crack_risk,
            evaluate_piece(wet, curve_careful()).crack_risk,
        )
        thick_dry = piece(thickness_mm=28.0)
        self.assertGreater(
            evaluate_piece(thick_dry, curve_rush()).crack_risk,
            evaluate_piece(thick_dry, curve_careful()).crack_risk,
        )
        self.assertEqual(evaluate_piece(piece(), curve_careful()).crack_risk, 0.0)

    def test_cracked_quality_capped_and_threshold_rule(self):
        outcome = evaluate_piece(piece(moisture=0.35, thickness_mm=25.0), curve_rush())
        self.assertTrue(outcome.cracked)  # no rng: risk >= 0.5 rule
        self.assertLessEqual(outcome.quality, 0.1)
        self.assertIn("cracked", outcome.defects)

    def test_deterministic_given_rng(self):
        p = piece(moisture=0.2, thickness_mm=14.0)
        a = evaluate_piece(p, curve_standard(), random.Random(7))
        b = evaluate_piece(p, curve_standard(), random.Random(7))
        self.assertEqual(a, b)


class Packing(unittest.TestCase):
    def test_packing_never_loses_pieces(self):
        for mix in ("uniform", "mixed", "wet", "thick"):
            pieces = generate_pieces(137, seed=3, mix=mix)
            loads = pack_loads(pieces)
            packed_ids = sorted(p.id for load in loads for p in load)
            self.assertEqual(packed_ids, sorted(p.id for p in pieces), mix)

    def test_oversize_pieces_get_own_load(self):
        tall = piece(id="tall", height_cm=80.0)
        wide = piece(id="wide", footprint_cm2=9999.0)
        normal = [piece(id=f"n{i}") for i in range(5)]
        loads = pack_loads([tall, wide] + normal)
        self.assertIn([tall], loads)
        self.assertIn([wide], loads)
        self.assertEqual(sum(len(load) for load in loads), 7)

    def test_shelf_capacity_respected_and_empty_input(self):
        pieces = generate_pieces(200, seed=1, mix="mixed")
        for load in pack_loads(pieces, shelf_area_cm2=2500.0, shelves_per_load=4):
            if len(load) > 1:  # singletons may be oversize-flagged
                self.assertLessEqual(
                    sum(p.footprint_cm2 for p in load), 4 * 2500.0 + 1e-9
                )
        self.assertEqual(pack_loads([]), [])


class Simulation(unittest.TestCase):
    def test_metric_keys_exact(self):
        pieces = generate_pieces(20, seed=42, mix="mixed")
        self.assertEqual(set(simulate_batch(pieces, curve_standard())), METRIC_KEYS)
        self.assertEqual(set(simulate_continuous(pieces)), METRIC_KEYS)

    def test_mixed_quality_below_uniform_on_same_curve(self):
        for fn in (curve_careful, curve_standard):
            uniform = simulate_batch(generate_pieces(100, 42, "uniform"), fn(), 42)
            mixed = simulate_batch(generate_pieces(100, 42, "mixed"), fn(), 42)
            self.assertLess(mixed["mean_quality"], uniform["mean_quality"], fn().name)

    def test_continuous_quality_higher_but_costlier_on_mixed(self):
        pieces = generate_pieces(100, seed=42, mix="mixed")
        batch = simulate_batch(pieces, curve_standard(), seed=42)
        continuous = simulate_continuous(pieces, seed=42)
        self.assertGreaterEqual(continuous["mean_quality"], batch["mean_quality"])
        self.assertGreater(continuous["cost_per_good"], batch["cost_per_good"])

    def test_continuous_cracking_rare_but_nonzero_for_wet(self):
        pieces = generate_pieces(200, seed=42, mix="wet")
        continuous = simulate_continuous(pieces, seed=42)
        batch = simulate_batch(pieces, curve_rush(), seed=42)
        self.assertGreater(continuous["cracked"], 0)
        self.assertLess(continuous["crack_rate"], batch["crack_rate"])
        self.assertLess(continuous["crack_rate"], 0.25)

    def test_energy_and_cost_formulas(self):
        pieces = generate_pieces(50, seed=42, mix="uniform")
        curve = curve_standard()
        result = simulate_batch(pieces, curve, seed=42)
        expected_energy = (
            result["loads"] * curve.duration_hours() * (curve.peak_c() / 1000.0) ** 2
        )
        self.assertAlmostEqual(result["energy_proxy"], expected_energy)
        self.assertAlmostEqual(
            result["cost_per_good"], expected_energy / max(result["good"], 1)
        )

    def test_determinism_and_empty_input(self):
        pieces = generate_pieces(60, seed=9, mix="mixed")
        self.assertEqual(
            simulate_batch(pieces, curve_rush(), seed=5),
            simulate_batch(pieces, curve_rush(), seed=5),
        )
        self.assertEqual(simulate_continuous(pieces, seed=5),
                         simulate_continuous(pieces, seed=5))
        empty = simulate_batch([], curve_standard())
        self.assertEqual(empty["pieces"], 0)
        self.assertEqual(empty["loads"], 0)
        self.assertEqual(empty["throughput_good_per_day"], 0.0)
        self.assertEqual(simulate_continuous([])["pieces"], 0)

    def test_generate_pieces_mixes_and_determinism(self):
        self.assertEqual(generate_pieces(10, 42, "mixed"),
                         generate_pieces(10, 42, "mixed"))
        self.assertNotEqual(generate_pieces(10, 42, "mixed"),
                            generate_pieces(10, 43, "mixed"))
        uniform = generate_pieces(50, 42, "uniform")
        self.assertTrue(all(p.target_cone == 6.0 and p.clay == "stoneware"
                            for p in uniform))
        wet = generate_pieces(50, 42, "wet")
        self.assertTrue(all(p.moisture >= 0.18 for p in wet))
        thick = generate_pieces(50, 42, "thick")
        self.assertTrue(all(p.thickness_mm >= 16.0 for p in thick))
        mixed = generate_pieces(100, 42, "mixed")
        self.assertTrue(all(5.0 <= p.target_cone <= 7.0 for p in mixed))
        self.assertGreater(len({p.clay for p in mixed}), 1)


if __name__ == "__main__":
    unittest.main()
