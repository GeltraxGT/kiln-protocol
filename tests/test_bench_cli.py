"""Slice B tests: SPEC, bench, and CLI.

The real core (slice A) may or may not be merged when these run, so the
refusal tests copy bench/CLI into a temp tree with no ``kiln`` package,
and the success tests copy them into a temp tree with a small stub core
implementing the CONTRACT.md API. Nothing here writes a real
bench/results.json or fabricates benchmark numbers for the repo.
"""

import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

STUB_CORE = '''
"""Stub core for slice B tests only (temp dir, never committed)."""


def generate_pieces(n, seed=42, mix="uniform"):
    return [(mix, seed, i) for i in range(n)]


def curve_careful():
    return "careful"


def curve_standard():
    return "standard"


def curve_rush():
    return "rush"


def _metrics(pieces, good, cracked, mean_quality, duration, energy):
    n = len(pieces)
    return {
        "pieces": n,
        "loads": 2,
        "good": good,
        "cracked": cracked,
        "mean_quality": mean_quality,
        "crack_rate": cracked / n,
        "good_rate": good / n,
        "duration_hours_per_load": duration,
        "throughput_good_per_day": good * 2.0,
        "energy_proxy": energy,
        "cost_per_good": energy / max(good, 1),
    }


def simulate_batch(pieces, curve, seed=42):
    base = {"careful": 80, "standard": 70, "rush": 50}[curve]
    return _metrics(
        pieces, base + (seed - 42), 5, 0.8, 10.0, 20.0
    )


def simulate_continuous(pieces, seed=42, overhead=1.8):
    return _metrics(pieces, 90 + (seed - 42), 1, 0.95, 8.0, 36.0)
'''


def run(argv, cwd):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=60
    )


class TempTree:
    """Copy bench/ and bin/ into a temp tree, optionally with a stub core."""

    def __init__(self, with_core=False):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="kiln-slice-b-"))
        (self.dir / "bench").mkdir()
        (self.dir / "bin").mkdir()
        shutil.copy(ROOT / "bench" / "bench.py", self.dir / "bench" / "bench.py")
        shutil.copy(ROOT / "bin" / "kiln", self.dir / "bin" / "kiln")
        os.chmod(self.dir / "bin" / "kiln", 0o755)
        if with_core:
            package = self.dir / "kiln"
            package.mkdir()
            (package / "__init__.py").write_text("")
            (package / "core.py").write_text(STUB_CORE)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Spec(unittest.TestCase):
    def test_spec_exists_and_is_explicitly_not_ietf(self):
        text = (ROOT / "SPEC.md").read_text()
        self.assertIn("not an IETF", text)
        self.assertIn("not an RFC", text)

    def test_spec_covers_required_topics(self):
        text = (ROOT / "SPEC.md").read_text().lower()
        for topic in (
            "heat work",
            "steam",
            "quartz",
            "packing",
            "continuous",
            "measurement",
            "cone lying",
            "moisture hiding",
            "honest limits",
            "invented constants",
            "no real kiln data",
        ):
            self.assertIn(topic, text, topic)


class BenchRefusal(unittest.TestCase):
    def setUp(self):
        self.tree = TempTree(with_core=False)
        self.addCleanup(self.tree.cleanup)

    def test_bench_refuses_without_core_and_writes_nothing(self):
        result = run(
            [sys.executable, "bench/bench.py"], cwd=self.tree.dir
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("refus", result.stderr.lower())
        self.assertFalse((self.tree.dir / "bench" / "results.json").exists())

    def test_bench_refusal_does_not_overwrite_existing_results(self):
        sentinel = self.tree.dir / "bench" / "results.json"
        sentinel.write_text("sentinel\n")
        result = run(
            [sys.executable, "bench/bench.py"], cwd=self.tree.dir
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(sentinel.read_text(), "sentinel\n")


class BenchWithCore(unittest.TestCase):
    def setUp(self):
        self.tree = TempTree(with_core=True)
        self.addCleanup(self.tree.cleanup)

    def test_bench_runs_all_scenarios_and_averages_seeds(self):
        result = run(
            [sys.executable, "bench/bench.py", "--n", "100"],
            cwd=self.tree.dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(
            (self.tree.dir / "bench" / "results.json").read_text()
        )
        self.assertTrue(data["simulation"])
        self.assertEqual(data["n_per_seed"], 100)
        self.assertGreaterEqual(len(data["seeds"]), 5)
        self.assertEqual(len(data["scenarios"]), 16)  # 4 mixes x 4 strategies
        combos = {(s["mix"], s["strategy"]) for s in data["scenarios"]}
        self.assertEqual(len(combos), 16)
        for scenario in data["scenarios"]:
            self.assertEqual(len(scenario["runs"]), len(data["seeds"]))
            self.assertIn("average", scenario)
        # Stub: careful good = 80 + (seed - 42), seeds 42..46 -> mean 82.
        careful = next(
            s for s in data["scenarios"]
            if s["mix"] == "uniform" and s["strategy"] == "careful"
        )
        self.assertAlmostEqual(careful["average"]["good"], 82.0)
        continuous = next(
            s for s in data["scenarios"]
            if s["mix"] == "mixed" and s["strategy"] == "continuous"
        )
        self.assertAlmostEqual(continuous["average"]["good"], 92.0)

    def test_bench_rejects_fewer_than_five_seeds(self):
        result = run(
            [sys.executable, "bench/bench.py", "--seeds", "1,2,3"],
            cwd=self.tree.dir,
        )
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.tree.dir / "bench" / "results.json").exists())


class Cli(unittest.TestCase):
    def test_cli_is_executable(self):
        mode = (ROOT / "bin" / "kiln").stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "bin/kiln must be executable")

    def test_usage_errors_exit_2(self):
        for argv in ([], ["bogus"], ["sim", "--mix", "bogus"],
                     ["sim", "--n", "0"], ["demo", "extra"]):
            result = run([sys.executable, "bin/kiln", *argv], cwd=ROOT)
            # sim/demo validate after core check in some orders; with no
            # core merged they refuse (2), with core they usage-error (2).
            self.assertEqual(result.returncode, 2, (argv, result.stderr))

    def test_cli_refuses_without_core(self):
        tree = TempTree(with_core=False)
        self.addCleanup(tree.cleanup)
        for argv in (["demo"], ["bench"], ["sim"]):
            result = run(
                [sys.executable, "bin/kiln", *argv], cwd=tree.dir
            )
            self.assertEqual(result.returncode, 2, (argv, result.stderr))
            self.assertIn("refus", result.stderr.lower())
        self.assertFalse((tree.dir / "bench" / "results.json").exists())

    def test_cli_demo_and_sim_with_core(self):
        tree = TempTree(with_core=True)
        self.addCleanup(tree.cleanup)
        demo = run([sys.executable, "bin/kiln", "demo"], cwd=tree.dir)
        self.assertEqual(demo.returncode, 0, demo.stderr)
        self.assertIn("Simulation", demo.stdout)
        self.assertIn("good", demo.stdout)

        sim = run(
            [sys.executable, "bin/kiln", "sim", "--mix", "wet",
             "--strategy", "rush", "--n", "10"],
            cwd=tree.dir,
        )
        self.assertEqual(sim.returncode, 0, sim.stderr)
        self.assertIn("mix=wet", sim.stdout)

        sim_json = run(
            [sys.executable, "bin/kiln", "sim", "--strategy",
             "continuous", "--json"],
            cwd=tree.dir,
        )
        self.assertEqual(sim_json.returncode, 0, sim_json.stderr)
        payload = json.loads(sim_json.stdout)
        self.assertTrue(payload["simulation"])
        self.assertEqual(payload["strategy"], "continuous")
        self.assertIn("cost_per_good", payload["metrics"])

    def test_cli_bench_with_core_writes_results(self):
        tree = TempTree(with_core=True)
        self.addCleanup(tree.cleanup)
        result = run(
            [sys.executable, "bin/kiln", "bench", "--n", "20"],
            cwd=tree.dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((tree.dir / "bench" / "results.json").is_file())


if __name__ == "__main__":
    unittest.main()
