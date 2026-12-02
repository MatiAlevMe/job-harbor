import unittest

from job_harbor import evaluation


class PrecisionRecallTests(unittest.TestCase):
    def test_precision_and_recall_at_k(self):
        labels = [1, 0, 1, 0]
        self.assertAlmostEqual(evaluation.precision_at_k(labels, 2), 0.5)
        self.assertAlmostEqual(evaluation.precision_at_k(labels, 4), 0.5)
        self.assertAlmostEqual(evaluation.recall_at_k(labels, 2), 0.5)
        self.assertAlmostEqual(evaluation.recall_at_k(labels, 4), 1.0)

    def test_short_ranking_uses_available_items(self):
        self.assertAlmostEqual(evaluation.precision_at_k([1, 0], 5), 0.5)
        self.assertAlmostEqual(evaluation.recall_at_k([1, 0], 5), 1.0)

    def test_no_relevant_items(self):
        self.assertEqual(evaluation.precision_at_k([0, 0], 2), 0.0)
        self.assertEqual(evaluation.recall_at_k([0, 0], 2), 0.0)
        self.assertEqual(evaluation.ndcg_at_k([0, 0], 2), 0.0)

    def test_invalid_k(self):
        with self.assertRaises(ValueError):
            evaluation.precision_at_k([1], 0)


class NDCGTests(unittest.TestCase):
    def test_known_dcg_and_ndcg(self):
        labels = [1, 0, 1]
        expected_dcg = 1.0 + 1.0 / 2.0
        self.assertAlmostEqual(evaluation.dcg_at_k(labels, 3), expected_dcg)
        expected_idcg = 1.0 + 1.0 / 1.584962500721156
        self.assertAlmostEqual(
            evaluation.ndcg_at_k(labels, 3), expected_dcg / expected_idcg
        )

    def test_ideal_order_is_one(self):
        self.assertAlmostEqual(evaluation.ndcg_at_k([1, 1, 0, 0], 4), 1.0)

    def test_perfect_ranking_at_k(self):
        self.assertAlmostEqual(evaluation.ndcg_at_k([1, 1, 0], 2), 1.0)


class CorrelationTests(unittest.TestCase):
    def test_pearson_perfect_positive_and_negative(self):
        self.assertAlmostEqual(evaluation.pearson([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertAlmostEqual(evaluation.pearson([1, 2, 3], [6, 4, 2]), -1.0)

    def test_pearson_constant_series(self):
        self.assertEqual(evaluation.pearson([1, 1, 1], [1, 2, 3]), 0.0)
        self.assertEqual(evaluation.pearson([1], [1]), 0.0)

    def test_spearman_handles_ties(self):
        self.assertAlmostEqual(
            evaluation.spearman([1, 2, 2, 3], [1, 2, 3, 4]),
            0.9486832980505138,
        )

    def test_mae(self):
        self.assertAlmostEqual(evaluation.mae([1, 2, 3], [2, 2, 5]), 1.0)
        self.assertEqual(evaluation.mae([], []), 0.0)

    def test_jaccard(self):
        self.assertAlmostEqual(evaluation.jaccard(["a", "b"], ["b", "c"]), 1 / 3)
        self.assertEqual(evaluation.jaccard([], []), 1.0)


class IntervalTests(unittest.TestCase):
    def test_wilson_known_case(self):
        low, high = evaluation.wilson_interval(50, 100)
        self.assertAlmostEqual(low, 0.4038, places=4)
        self.assertAlmostEqual(high, 0.5962, places=4)

    def test_wilson_edges(self):
        self.assertEqual(evaluation.wilson_interval(0, 0), (0.0, 0.0))
        low, high = evaluation.wilson_interval(0, 10)
        self.assertEqual(low, 0.0)
        self.assertAlmostEqual(high, 0.2775, places=4)
        low, high = evaluation.wilson_interval(10, 10)
        self.assertAlmostEqual(low, 0.7225, places=4)
        self.assertEqual(high, 1.0)

    def test_wilson_rejects_invalid_input(self):
        with self.assertRaises(ValueError):
            evaluation.wilson_interval(11, 10)

    def test_bootstrap_constant_statistic(self):
        low, high = evaluation.bootstrap_interval(
            [5, 5, 5], lambda sample: sum(sample) / len(sample)
        )
        self.assertAlmostEqual(low, 5.0)
        self.assertAlmostEqual(high, 5.0)

    def test_bootstrap_is_reproducible(self):
        items = list(range(20))
        first = evaluation.bootstrap_interval(items, lambda s: sum(s) / len(s), seed=7)
        second = evaluation.bootstrap_interval(items, lambda s: sum(s) / len(s), seed=7)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
