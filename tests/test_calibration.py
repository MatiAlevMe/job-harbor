import unittest

from job_harbor.matcher.calibration import calibrate_llm_score


class CalibrationTest(unittest.TestCase):
    def test_neutral_llm_keeps_keyword_score(self):
        self.assertEqual(calibrate_llm_score(75, 70), 75)

    def test_strong_fit_adds_a_bounded_adjustment(self):
        self.assertEqual(calibrate_llm_score(82, 85), 86.5)

    def test_weak_fit_subtracts_a_bounded_adjustment(self):
        self.assertEqual(calibrate_llm_score(80, 60), 77)

    def test_clear_mismatch_is_capped(self):
        # 81 + 0.3 * (10 - 70) = 63, then the <30 cap drops it to 40.
        self.assertEqual(calibrate_llm_score(81, 10), 40)

    def test_low_score_is_capped_without_rejecting(self):
        # 81 + 0.3 * (45 - 70) = 73.5, then the <50 cap drops it to 60.
        self.assertEqual(calibrate_llm_score(81, 45), 60)

    def test_adjustment_never_exceeds_max_adjust(self):
        self.assertEqual(calibrate_llm_score(50, 100), 59)
        self.assertEqual(calibrate_llm_score(50, 0), 40)

    def test_cap_does_not_raise_a_low_keyword_score(self):
        self.assertEqual(calibrate_llm_score(30, 45), 22.5)

    def test_scores_are_clamped_to_0_100(self):
        self.assertEqual(calibrate_llm_score(105, 105), 100)
        self.assertEqual(calibrate_llm_score(-10, -10), 0)

    def test_custom_parameters(self):
        self.assertEqual(
            calibrate_llm_score(
                70,
                90,
                neutral=50,
                weight=0.5,
                max_adjust=5,
            ),
            75,
        )


if __name__ == "__main__":
    unittest.main()
