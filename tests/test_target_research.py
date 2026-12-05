import unittest

from src.target_research import HOUR, feature_columns, study, target_examples


class Inputs:
    def values(self, bars, index):
        return {"regime": {"range": 0.02}, "dex": {"liquidity": index, "invalid": "text"}}, {}


class TargetResearchTests(unittest.TestCase):
    def bars(self, count):
        return [
            {"t": HOUR * (index + 1), "c": 100.0, "h": 110.0 if index % 2 else 101.0,
             "l": 90.0 if index % 2 else 99.0}
            for index in range(count)
        ]

    def test_examples_cancel_windows_crossing_a_gap(self):
        bars = self.bars(28)
        del bars[25]
        self.assertEqual(target_examples(bars, 2, 1.05, Inputs()), [])
        self.assertEqual([hit for _, hit in target_examples(self.bars(29), 2, .95, Inputs())],
                         [1, 1])

    def test_automatic_columns_require_current_numeric_value_and_training_coverage(self):
        data = Inputs()
        values, _ = data.values([], 1)
        rows = [(values, None)] * 20
        self.assertEqual(feature_columns(rows, values), [("dex", "liquidity"), ("regime", "range")])
        self.assertEqual(feature_columns(rows[:19], values), [])

    def test_stale_candles_do_not_produce_an_estimate(self):
        result = study(self.bars(100), 105, 1, Inputs(), 104 * HOUR)
        self.assertEqual(result["status"], "stale_reference")
        self.assertNotIn("hit_probability", result)

    def test_candidate_can_pass_when_a_registered_source_adds_signal(self):
        class MappedInputs(Inputs):
            def values(self, bars, index):
                return {"regime": {"range": .02}, "dex": {"liquidity": index % 2}}, {}
        result = study(self.bars(240), 105, 1, MappedInputs(), 241 * HOUR)
        self.assertEqual(result["status"], "experimental")
        self.assertLess(result["hit_probability"], .2)
        self.assertLess(result["multisource_brier"], result["candle_brier"])

    def test_multisource_must_beat_both_baselines(self):
        bars = self.bars(240)
        result = study(bars, 105, 1, Inputs(), 241 * HOUR)
        self.assertEqual(result["status"], "research_gate_not_met")
        self.assertNotIn("hit_probability", result)
        self.assertGreaterEqual(result["validation_samples"], 20)


if __name__ == "__main__":
    unittest.main()
