import unittest

from examples.scheduling_comparison import run_comparison


class SchedulingComparisonTests(unittest.TestCase):
    def test_distributed_strategy_improves_balance_metrics(self):
        result = run_comparison()
        baseline = result["baseline"]
        current = result["current"]
        self.assertEqual(len(baseline["plans"]), 12)
        self.assertEqual(len(current["plans"]), 12)
        self.assertEqual(baseline["metrics"], {
            "daily_minutes": [240, 0, 0, 0, 0, 0, 0],
            "variance": 7053.06,
            "longest_continuous_minutes": 260,
            "active_days": 1,
            "total_minutes": 240,
        })
        self.assertEqual(current["metrics"], {
            "daily_minutes": [40, 40, 40, 40, 40, 20, 20],
            "variance": 81.63,
            "longest_continuous_minutes": 50,
            "active_days": 7,
            "total_minutes": 240,
        })


if __name__ == "__main__":
    unittest.main()
