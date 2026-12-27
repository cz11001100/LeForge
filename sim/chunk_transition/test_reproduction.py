"""Numerical regression checks and closed-loop protocol invariants."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

import numpy as np

from .analytic import single_joint
from .benchmark import Hold, ProtocolConfig, paper_groups, run_episode, summarize
from .core import METHODS, Window, blend_chunk
from .metrics import trajectory_metrics


class AnalyticTest(unittest.TestCase):
    def test_table3_at_published_precision(self):
        expected = {
            "raw": (0.1710, 407.50, 40375.00, 0.00000),
            "linear": (0.0342, 102.00, 5650.00, 0.00910),
            "cubic": (0.0178, 71.24, 2778.00, 0.00901),
            "quintic": (0.0099, 94.91, 4950.00, 0.00896),
            "full": (0.0174, 84.53, 4422.00, 0.00826),
        }
        for method, reference in expected.items():
            with self.subTest(method=method):
                row, q = single_joint(method)
                self.assertEqual(len(q), 61)
                self.assertAlmostEqual(row["distance_rad"], 0.171)
                self.assertEqual(row["k"], 0 if method == "raw" else 5)
                keys = ("first_step_rad", "peak_acc", "peak_jerk", "mean_offset_rad")
                for key, value, digits in zip(keys, reference, (4, 2, 2, 5)):
                    self.assertAlmostEqual(row[key], value, places=digits)

    def test_fig7_nonmonotonic_jerk(self):
        scan = [single_joint("motion", k)[0] for k in range(2, 11)]
        jerk = [r["peak_jerk"] for r in scan]
        self.assertLess(jerk[0], jerk[1])
        self.assertTrue(np.all(np.diff(jerk[1:]) < 0))
        self.assertTrue(np.all(np.diff([r["mean_offset_rad"] for r in scan]) > 0))
        self.assertAlmostEqual(jerk[3], 4422)

    def test_window_distance_and_shape(self):
        w = Window()
        self.assertEqual(
            [w.adaptive(d) for d in (0, 0.05, 0.1, 0.171, 0.2, 0.3, 1)],
            [2, 3, 4, 5, 6, 8, 8],
        )
        pred = np.tile([0.12, 0.16], (12, 1))
        before = pred.copy()
        for method in METHODS:
            result = blend_chunk(pred, np.zeros((2, 2)), method)
            self.assertAlmostEqual(result.distance, 0.2)
            if method == "full":
                self.assertEqual(result.k, 6)
            tail = max(result.k - 1, 0)
            np.testing.assert_array_equal(result.commands[tail:], before[tail:])
            np.testing.assert_array_equal(pred, before)

    def test_startup_short_chunks_and_invalid_input(self):
        pred = np.ones((3, 1))
        np.testing.assert_array_equal(blend_chunk(pred).commands, pred)
        once = blend_chunk(pred, np.zeros((1, 1)))
        self.assertEqual(once.k, 3)
        np.testing.assert_array_equal(
            once.commands, blend_chunk(pred, np.zeros((2, 1))).commands
        )
        for bad in ([], [[np.nan]], [[np.inf]], np.empty((0, 1))):
            with self.assertRaises(ValueError):
                blend_chunk(bad)
        with self.assertRaises(ValueError):
            blend_chunk(pred, np.zeros((2, 3)))
        with self.assertRaises(ValueError):
            blend_chunk(pred, method="unknown")


class ProtocolTest(unittest.TestCase):
    def test_success_hold_and_strict_drop(self):
        hold = Hold(ProtocolConfig())
        for t in range(100):
            self.assertIsNone(hold.update(t, 0.1))
        self.assertEqual(hold.update(100, 0.1), "success")
        hold = Hold(ProtocolConfig())
        self.assertIsNone(hold.update(1, 0.14))
        self.assertIsNone(hold.update(2, 0.11))
        self.assertEqual(hold.update(3, 0.109), "drop")
        hold = Hold(ProtocolConfig())
        hold.update(0, 0.10)
        hold.update(60, 0.095)
        self.assertIsNone(hold.update(100, 0.10))

    def test_boundary_indices_and_norms(self):
        q = np.zeros((40, 2))
        q[4:] = [3, 4]
        q[30:] = [100, 200]
        m = trajectory_metrics(q, 1, np.array([4]), radius=0)
        self.assertEqual(m["mean_jump_rad"], 5)
        self.assertEqual(m["boundary_peak_acc"], 5)
        self.assertEqual(m["boundary_peak_jerk"], 5)
        self.assertEqual(
            trajectory_metrics(q, 1, np.array([4]))["boundary_peak_jerk"], 10
        )
        self.assertEqual(
            trajectory_metrics(q, 1, np.array([16]))["boundary_peak_jerk"], 10
        )
        no_boundary = trajectory_metrics(q[:6], 1, np.array([], dtype=int))
        self.assertIsNone(no_boundary["boundary_peak_jerk"])
        self.assertEqual(no_boundary["mean_jerk"], 5)
        self.assertEqual(no_boundary["jerk_energy"], 125)

    def test_groups_and_success_only_timing(self):
        groups = paper_groups()
        self.assertEqual(len(set(groups)), 26)
        self.assertIn(("motion", 0.0), groups)
        self.assertNotIn(("motion", 0.05), groups)
        row = {
            "method": "raw",
            "sigma_rad": 0,
            "outcome": "timeout",
            "completion_s": None,
        }
        self.assertIsNone(summarize([row])["completion_s_mean"])
        group = summarize([row, dict(row, outcome="success", completion_s=4)])
        self.assertEqual(group["completion_s_mean"], 4)
        self.assertEqual(group["success_rate"], 0.5)

    def test_only_sent_targets_contribute_to_next_boundary(self):
        class Stub:
            def reset(self, seed, shape):
                return np.zeros(1)

            def predict(self, step, observation, horizon):
                if step == 0:
                    return np.array([[0.0], [0.3], [7.0], [8.0]]), np.arange(4)
                return np.full((4, 1), 0.25), np.arange(4)

            def step(self, target, grip):
                return np.minimum(target, 0.1), target * 0.5, 0, False

        with tempfile.TemporaryDirectory() as tmp:
            cfg = ProtocolConfig(horizon=4, replan=2, max_steps=5)
            trace = Path(tmp) / "episode.npz"
            row = run_episode(Stub(), cfg, 12, "cube", 0, "full", trace)
            self.assertEqual(row["outcome"], "truncated")
            with np.load(trace) as data:
                np.testing.assert_array_equal(data["boundaries"], [2, 4])
                np.testing.assert_array_equal(data["gripper"], [0, 1, 0, 1, 0])
                self.assertAlmostEqual(data["distance_rad"][2], 0.15)
                self.assertEqual(data["k"][2], 4)
                self.assertAlmostEqual(data["q_cmd"][1, 0], 0.1)
                self.assertAlmostEqual(data["q_actual"][1, 0], 0.15)
                self.assertAlmostEqual(
                    data["q_actual"][2, 0], (0.2 + 0.05 * 0.103515625) * 0.5
                )

    @unittest.skipUnless(
        importlib.util.find_spec("mujoco"), "MuJoCo optional for numerical checks"
    )
    def test_mujoco_paired_noise_and_physical_contact(self):
        from .proxy import Proxy

        cfg = ProtocolConfig()
        backend = Proxy(cfg.dt)
        with tempfile.TemporaryDirectory() as tmp:
            for seed, shape in enumerate(backend.shapes):
                errors = []
                for method in ("raw", "full"):
                    path = Path(tmp) / f"{method}.npz"
                    row = run_episode(backend, cfg, seed, shape, 0.005, method, path)
                    self.assertEqual(row["outcome"], "success")
                    with np.load(path) as data:
                        self.assertTrue(data["contact"].any())
                        b = data["boundaries"]
                        errors.append(data["q_observed"][1:] - data["q_actual"][b - 1])
                        np.testing.assert_array_equal(b, np.arange(8, row["steps"], 8))
                count = min(map(len, errors))
                np.testing.assert_allclose(
                    errors[0][:count], errors[1][:count], atol=1e-12
                )


if __name__ == "__main__":
    unittest.main()
